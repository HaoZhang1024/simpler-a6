/*
 * Copyright (c) PyPTO Contributors.
 * This program is free software, you can redistribute it and/or modify it under the terms and conditions of
 * CANN Open Software License Agreement Version 2.0 (the "License").
 * Please refer to the License for details. You may not use this file except in compliance with the License.
 * THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
 * INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
 * See LICENSE in the root of the software repository for the full text of the License.
 * -----------------------------------------------------------------------------------------------------------
 */
#include "host/scheduler_notification_address.h"

#include <acl/acl.h>
#include <rt_external_device.h>

#include <array>
#include <charconv>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>

extern "C" void launch_cntnotify_probe(uint32_t *, uint32_t *, uint32_t *, void *);

namespace {

void check(int status, const char *operation) {
    if (status != ACL_SUCCESS) throw std::runtime_error(std::string(operation) + " rc=" + std::to_string(status));
}

class Session {
public:
    explicit Session(int device) :
        device_(device) {}

    ~Session() {
        if (!in_flight_) (void)close();
    }

    void open_device() {
        check(aclInit(nullptr), "aclInit");
        initialized_ = true;
        check(aclrtSetDevice(device_), "aclrtSetDevice");
        device_set_ = true;
        const char *soc = aclrtGetSocName();
        if (soc == nullptr || std::string_view(soc).substr(0, 9) != "Ascend960") {
            throw std::runtime_error(std::string("Expected an Ascend960 device, got ") + (soc == nullptr ? "unknown" : soc));
        }
        soc_ = soc;
        check(aclrtGetDeviceInfo(device_, ACL_DEV_ATTR_CUBE_CORE_NUM, &cubes_), "query cube count");
        check(aclrtGetDeviceInfo(device_, ACL_DEV_ATTR_VECTOR_CORE_NUM, &vectors_), "query vector count");
        if (cubes_ < 1) throw std::runtime_error("Device has no available cube core");
        std::cerr << "device=" << device_ << " soc=" << soc_ << " cubes=" << cubes_ << " vectors=" << vectors_ << '\n';
    }

    void describe() const {
        std::cout << "{\"passed\":true,\"device\":" << device_ << ",\"soc\":\"" << soc_ << "\",\"aic\":" << cubes_
                  << ",\"aiv\":" << vectors_ << "}\n";
    }

    void open_counter() {
        check(aclrtCreateStream(&stream_), "aclrtCreateStream");
        check(aclrtCntNotifyCreate(&handle_, 0), "aclrtCntNotifyCreate");
        check(aclrtCntNotifyGetId(handle_, &mapping_.resId), "aclrtCntNotifyGetId");
        rtDevResAddrInfo result{&set_address_, &mapping_bytes_};
        check(rtGetDevResAddress(&mapping_, &result), "rtGetDevResAddress(CP1, RECORD)");
        mapped_ = true;
        inc_address_ = a5_soc_sram_add_address(set_address_);
        if (inc_address_ == 0 || mapping_bytes_ < sizeof(uint32_t)) {
            throw std::runtime_error("Invalid CntNotify SET/INC address or mapping size");
        }
        check(aclrtMalloc(&readings_, sizeof(Values), ACL_MEM_MALLOC_HUGE_FIRST), "allocate readback");
    }

    using Values = std::array<uint32_t, 3>;

    Values run() {
        check(aclrtMemset(readings_, sizeof(Values), 0xff, sizeof(Values)), "initialize readback");
        in_flight_ = true;
        launch_cntnotify_probe(
            reinterpret_cast<uint32_t *>(set_address_), reinterpret_cast<uint32_t *>(inc_address_),
            static_cast<uint32_t *>(readings_), stream_
        );
        const int status = aclrtSynchronizeStreamWithTimeout(stream_, 10000);
        if (status != ACL_SUCCESS) {
            // The kernel may still refer to the mapping. End this process with its lease intact.
            std::cerr << "CntNotify kernel sync rc=" << status << '\n';
            std::cout << "{\"passed\":false,\"stage\":\"sync\",\"rc\":" << status << "}" << std::endl;
            std::_Exit(EXIT_FAILURE);
        }
        in_flight_ = false;
        Values result{};
        check(
            aclrtMemcpy(result.data(), sizeof(result), readings_, sizeof(result), ACL_MEMCPY_DEVICE_TO_HOST),
            "copy readback"
        );
        return result;
    }

    uint32_t mapping_bytes() const { return mapping_bytes_; }

    bool close() {
        const auto release = [](int status, const char *operation) {
            if (status == ACL_SUCCESS) return true;
            std::cerr << operation << " rc=" << status << '\n';
            return false;
        };
        if (readings_ != nullptr && !release(aclrtFree(readings_), "release readback")) return false;
        readings_ = nullptr;
        if (mapped_ && !release(rtReleaseDevResAddress(&mapping_), "release SET mapping")) return false;
        mapped_ = false;
        if (handle_ != nullptr && !release(aclrtCntNotifyDestroy(handle_), "destroy CntNotify")) return false;
        handle_ = nullptr;
        if (stream_ != nullptr && !release(aclrtDestroyStream(stream_), "destroy stream")) return false;
        stream_ = nullptr;
        if (device_set_ && !release(aclrtResetDevice(device_), "release device context")) return false;
        device_set_ = false;
        if (initialized_ && !release(aclFinalize(), "aclFinalize")) return false;
        initialized_ = false;
        return true;
    }

private:
    int device_;
    std::string soc_;
    int64_t cubes_{0};
    int64_t vectors_{0};
    bool initialized_{false};
    bool device_set_{false};
    bool mapped_{false};
    bool in_flight_{false};
    aclrtStream stream_{nullptr};
    aclrtCntNotify handle_{nullptr};
    rtDevResInfo mapping_{0, RT_PROCESS_CP1, RT_RES_TYPE_STARS_CNT_NOTIFY_RECORD, 0, 0};
    uint64_t set_address_{0};
    uint64_t inc_address_{0};
    uint32_t mapping_bytes_{0};
    void *readings_{nullptr};
};

int parse_device(const char *arg) {
    const std::string_view value(arg);
    int device = -1;
    const auto parsed = std::from_chars(value.begin(), value.end(), device);
    if (parsed.ec != std::errc{} || parsed.ptr != value.end() || device < 0) {
        throw std::invalid_argument("Expected a nonnegative logical A6 device ID");
    }
    if (const char *allocated = std::getenv("TASK_DEVICE"); allocated && std::string_view(allocated) != value) {
        throw std::invalid_argument("Use the device allocated by task-submit");
    }
    return device;
}

}  // namespace

int main(int argc, char **argv) {
    const bool inventory = argc == 3 && std::string_view(argv[2]) == "--identify";
    if (argc != 2 && !inventory) {
        std::cerr << "usage: cntnotify_probe DEVICE [--identify]\n";
        return 2;
    }
    try {
        const int device = parse_device(argv[1]);
        Session session(device);
        session.open_device();
        if (inventory) {
            if (!session.close()) return EXIT_FAILURE;
            session.describe();
            return EXIT_SUCCESS;
        }
        session.open_counter();
        const auto first = session.run();
        const auto second = session.run();
        constexpr Session::Values expected{0, 1, 2};
        const bool clean = session.close();
        const bool passed = first == expected && second == expected && clean;
        std::cout << "{\"passed\":" << (passed ? "true" : "false") << ",\"device\":" << device
                  << ",\"mapping_bytes\":" << session.mapping_bytes() << ",\"inc_offset\":" << SOC_SRAM_ADD_OFFSET
                  << ",\"readings\":[[" << first[0] << ',' << first[1] << ',' << first[2] << "],["
                  << second[0] << ',' << second[1] << ',' << second[2] << "]]}\n";
        return passed ? EXIT_SUCCESS : EXIT_FAILURE;
    } catch (const std::exception &error) {
        std::cerr << error.what() << '\n';
        std::cout << "{\"passed\":false}\n";
        return EXIT_FAILURE;
    }
}
