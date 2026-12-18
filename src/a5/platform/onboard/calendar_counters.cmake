# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------

set(SIMPLER_A6_COMPLETION_COUNTERS cntnotify CACHE STRING "A6 calendar completion counters")
set_property(CACHE SIMPLER_A6_COMPLETION_COUNTERS PROPERTY STRINGS cntnotify gm-lddev gm-atomic hscb hscb-waitspr hscb-mixed-waitspr
    hscb-hwts-entry hscb-hwts-pipe hscb-hwts-early hscb-direct hscb-direct-hwts)
if(SIMPLER_A6_COMPLETION_COUNTERS STREQUAL "cntnotify")
    set(A6_COUNTER_DEFINITION "")
elseif(NOT SIMPLER_PLATFORM_A6 OR NOT SIMPLER_RUNTIME_NAME STREQUAL "host_build_graph")
    message(FATAL_ERROR "This completion backend requires the A6 host_build_graph runtime")
elseif(SIMPLER_A6_COMPLETION_COUNTERS STREQUAL "gm-lddev")
    set(A6_COUNTER_DEFINITION SIMPLER_A6_GM_COUNTER_LOAD=1)
elseif(SIMPLER_A6_COMPLETION_COUNTERS STREQUAL "gm-atomic")
    set(A6_COUNTER_DEFINITION SIMPLER_A6_GM_COUNTER_LOAD=2)
elseif(SIMPLER_A6_COMPLETION_COUNTERS STREQUAL "hscb")
    set(A6_COUNTER_DEFINITION SIMPLER_A6_HSCB_COUNTERS=1)
elseif(SIMPLER_A6_COMPLETION_COUNTERS STREQUAL "hscb-waitspr")
    set(A6_COUNTER_DEFINITION SIMPLER_A6_HSCB_COUNTERS=2)
elseif(SIMPLER_A6_COMPLETION_COUNTERS STREQUAL "hscb-mixed-waitspr")
    set(A6_COUNTER_DEFINITION SIMPLER_A6_HSCB_COUNTERS=3)
elseif(SIMPLER_A6_COMPLETION_COUNTERS STREQUAL "hscb-hwts-entry")
    set(A6_COUNTER_DEFINITION SIMPLER_A6_HSCB_COUNTERS=4)
elseif(SIMPLER_A6_COMPLETION_COUNTERS STREQUAL "hscb-hwts-pipe")
    set(A6_COUNTER_DEFINITION SIMPLER_A6_HSCB_COUNTERS=5)
elseif(SIMPLER_A6_COMPLETION_COUNTERS STREQUAL "hscb-hwts-early")
    set(A6_COUNTER_DEFINITION SIMPLER_A6_HSCB_COUNTERS=6)
elseif(SIMPLER_A6_COMPLETION_COUNTERS STREQUAL "hscb-direct")
    set(A6_COUNTER_DEFINITION SIMPLER_A6_HSCB_COUNTERS=7)
elseif(SIMPLER_A6_COMPLETION_COUNTERS STREQUAL "hscb-direct-hwts")
    set(A6_COUNTER_DEFINITION SIMPLER_A6_HSCB_COUNTERS=8)
else()
    message(FATAL_ERROR "Unknown A6 completion counter mode: ${SIMPLER_A6_COMPLETION_COUNTERS}")
endif()
