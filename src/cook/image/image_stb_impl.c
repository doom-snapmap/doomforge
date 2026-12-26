/* image_stb_impl.c -- Single translation unit compiling vendored stb_image,
 * stb_image_write, and stb_dxt implementations.
 */
#define _CRT_SECURE_NO_WARNINGS

#ifdef _MSC_VER
#pragma warning(push)
#pragma warning(disable: 4100 4244 4267 4456 4457 4505 4701 4996)
#endif

#define STB_IMAGE_IMPLEMENTATION
#include "stb/stb_image.h"

#define STB_IMAGE_WRITE_IMPLEMENTATION
#include "stb/stb_image_write.h"

#define STB_DXT_IMPLEMENTATION
#include "stb/stb_dxt.h"

#ifdef _MSC_VER
#pragma warning(pop)
#endif
