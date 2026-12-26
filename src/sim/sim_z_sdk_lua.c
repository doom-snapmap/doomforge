/* sim_z_sdk_lua.c -- Pure lookup helper over SH_SCRIPT_SDK_LIBS (script_sdk_lua.c)
 * for offline C Lua 5.4.9 simulation.
 */
#include "script/script_sdk.h"

#include <string.h>

const sh_script_sdk_lib *sh_script_sdk_find(const char *name)
{
    if (!name || !name[0]) return NULL;
    for (size_t i = 0; SH_SCRIPT_SDK_LIBS[i].name != NULL; i++) {
        if (strcmp(SH_SCRIPT_SDK_LIBS[i].name, name) == 0) {
            return &SH_SCRIPT_SDK_LIBS[i];
        }
    }
    return NULL;
}
