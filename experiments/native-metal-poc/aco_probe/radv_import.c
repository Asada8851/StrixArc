// SPDX-License-Identifier: MIT
/* Restricted host probe: address formats from pinned Mesa radv_shader.c. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "nir.h"
#include "nir_spirv.h"
#include "spirv_info.h"
#include "util/ralloc.h"

#ifdef STRIX_PROBE_SHADER_INFO
int strix_probe_shader_info(nir_shader *nir);
#endif
#ifdef STRIX_PROBE_RADV_REFERENCE
int strix_probe_radv_reference(const uint32_t *words, size_t bytes, const char *entry);
#endif

#ifdef NDEBUG
#error This probe requires NIR validation in a debug or debugoptimized Mesa build.
#endif

static void
diagnostic(void *data, enum nir_spirv_debug_level level, size_t offset, const char *message)
{
   if (level >= NIR_SPIRV_DEBUG_LEVEL_WARNING) {
      *(bool *)data = true;
      fprintf(stderr, "SPIR-V at %zu: %s\n", offset, message);
   }
}

int
main(int argc, char **argv)
{
   if (argc != 3)
      return 2;
   FILE *file = fopen(argv[1], "rb");
   if (!file)
      return 2;
   /* The driver wrapper independently validates SPIR-V before invoking us. */
   uint32_t words[4096];
   size_t bytes = fread(words, 1, sizeof(words), file);
   bool complete = feof(file) && !ferror(file);
   fclose(file);
   if (!complete || bytes < 20 || bytes % 4 || words[0] != 0x07230203u)
      return 2;
#ifdef STRIX_PROBE_RADV_REFERENCE
   return strix_probe_radv_reference(words, bytes, argv[2]);
#endif

   bool rejected = false;
   const struct spirv_capabilities caps = { .Shader = true };
   const struct spirv_to_nir_options options = {
      .environment = NIR_SPIRV_VULKAN,
      .capabilities = &caps,
      .ubo_addr_format = nir_address_format_vec2_index_32bit_offset,
      .ssbo_addr_format = nir_address_format_vec2_index_32bit_offset,
      .phys_ssbo_addr_format = nir_address_format_64bit_global,
      .push_const_addr_format = nir_address_format_logical,
      .shared_addr_format = nir_address_format_32bit_offset,
      .constant_addr_format = nir_address_format_64bit_global,
      .debug = { .func = diagnostic, .private_data = &rejected },
   };
   const struct nir_shader_compiler_options compiler = {0};
   glsl_type_singleton_init_or_ref();
   nir_shader *nir = spirv_to_nir(words, bytes / 4, NULL, MESA_SHADER_COMPUTE, argv[2], &options, &compiler);
   int status = 2;
   if (nir && !rejected) {
      nir_validate_shader(nir, "restricted RADV-format import");
      /* Selected early radv_shader.c passes only. No layout or descriptor ABI. */
      nir_lower_explicit_io(nir, nir_var_mem_push_const, nir_address_format_32bit_offset);
      nir_lower_explicit_io(nir, nir_var_mem_ubo | nir_var_mem_ssbo,
                            nir_address_format_vec2_index_32bit_offset);
      nir_validate_shader(nir, "restricted RADV-format explicit IO");
#ifdef STRIX_PROBE_SHADER_INFO
      status = strix_probe_shader_info(nir);
#else
      nir_print_shader(nir, stdout);
      status = 0;
#endif
   }
   ralloc_free(nir);
   glsl_type_singleton_decref();
   return status;
}
