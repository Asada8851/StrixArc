// SPDX-License-Identifier: MIT
/* Compiler-only use of the pinned RADV reference path. No device/winsys. */
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>

#include "ac_gpu_info.h"
#include "radv_descriptor_set.h"
#include "radv_pipeline_compute.h"
#include "radv_shader.h"
#include "vk_debug_report.h"

int strix_probe_radv_reference(const uint32_t *words, size_t bytes, const char *entry);

int
strix_probe_radv_reference(const uint32_t *words, size_t bytes, const char *entry)
{
   struct radeon_info gpu = { .family = CHIP_STRIX1, .gfx_level = GFX11_5, .has_graphics = true };
   ac_fill_compiler_info(&gpu, NULL, false);
   struct vk_debug_report debug_report = {0};
   list_inithead(&debug_report.callbacks);
   struct radv_compiler_info compiler = {
      .ac = &gpu.compiler_info,
      .key.cs_wave_size = 64, .key.load_grid_size_from_user_sgpr = true,
      .debug.family = CHIP_STRIX1,
      .debug.debug_report = &debug_report,
      .subgroup_size = 64, .min_subgroup_size = 32, .max_subgroup_size = 64,
      .spirv_caps.Shader = true,
      .buffer_descriptor_size = RADV_BUFFER_DESC_SIZE, .buffer_descriptor_alignment = 4,
   };
   radv_get_nir_options(&compiler);
   const unsigned count = 4;
   struct radv_descriptor_set_layout *set = calloc(1, sizeof(*set) + count * sizeof(set->binding[0]));
   if (!set)
      return 2;
   set->binding_count = count;
   set->size = count * RADV_BUFFER_DESC_SIZE;
   for (unsigned i = 0; i < count; ++i) {
      set->binding[i].type = i == 3 ? VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER : VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
      set->binding[i].size = RADV_BUFFER_DESC_SIZE;
      set->binding[i].offset = i * RADV_BUFFER_DESC_SIZE;
      set->binding[i].array_size = 1;
   }
   struct radv_shader_stage stage = {
      .stage = MESA_SHADER_COMPUTE, .next_stage = MESA_SHADER_NONE,
      .spirv = { .data = (const char *)words, .size = bytes }, .entrypoint = entry,
      .key.subgroup_required_size = RADV_REQUIRED_WAVE32, .layout.num_sets = 1,
   };
   stage.layout.set[0].layout = set;
   struct radv_shader_debug_info debug = {0};
   glsl_type_singleton_init_or_ref();
   struct radv_shader_binary *binary = radv_compile_cs(&compiler, &stage, false, &debug);
   int result = 2;
   if (binary && binary->type == RADV_BINARY_TYPE_LEGACY) {
      const struct radv_shader_binary_legacy *bin = (const void *)binary;
      const struct ac_shader_config *c = &binary->config;
      if (!bin->stats_size && !bin->symbols_size && bin->code_size && bin->code_size <= 16384 &&
          bin->code_size % 4 == 0 && bin->exec_size <= bin->code_size) {
         printf("{\"wave_size\":%u,\"code_dw\":%u,\"exec_bytes\":%u,\"sgprs\":%u,\"vgprs\":%u,"
                "\"lds_bytes\":%u,\"scratch_bytes_per_wave\":%u,\"wgp_mode\":%s,\"symbols\":0,\"constant_bytes\":null,"
                "\"user_sgprs\":%u,\"inline_push_mask\":%" PRIu64 ",\"set0_sgpr\":%d,"
                "\"rsrc1\":%u,\"rsrc2\":%u,\"rsrc3\":%u,\"float_mode\":%u,\"mem_ordered\":%u,"
                "\"shared_vgprs\":%u,\"instruction_prefetch_distance\":%u,\"machine_code_hex\":\"",
                binary->info.wave_size, bin->code_size / 4, bin->exec_size, c->num_sgprs, c->num_vgprs, c->lds_size,
                c->scratch_bytes_per_wave, c->wgp_mode ? "true" : "false", stage.args.num_user_sgprs,
                stage.args.ac.inline_push_const_mask, stage.args.user_sgprs_locs.descriptor_sets[0].sgpr_idx,
                c->rsrc1, c->rsrc2, c->rsrc3, c->float_mode, (unsigned)c->mem_ordered,
                c->num_shared_vgprs, (unsigned)compiler.hw.instr_prefetch_distance);
         for (unsigned i = 0; i < bin->code_size; ++i)
            printf("%02x", (unsigned)bin->data[i]);
         puts("\"}");
         result = 0;
      }
   }
   free(binary);
   ralloc_free(stage.nir);
   glsl_type_singleton_decref();
   free(set);
   return result;
}
