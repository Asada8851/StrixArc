// SPDX-License-Identifier: MIT
#include <inttypes.h>
#include <stdio.h>

#include "ac_gpu_info.h"
#include "radv_pipeline.h"
#include "radv_shader.h"

int strix_probe_shader_info(nir_shader *nir);

int
strix_probe_shader_info(nir_shader *nir)
{
   if (nir->info.stage != MESA_SHADER_COMPUTE || nir->info.workgroup_size_variable ||
       nir->info.workgroup_size[0] != 32 || nir->info.workgroup_size[1] != 1 ||
       nir->info.workgroup_size[2] != 1 || !exec_list_is_singular(&nir->functions))
      return 2;
   nir_function_impl *impl = nir_shader_get_entrypoint(nir);
   if (!impl)
      return 2;

   /* Select wave32 for the experiment; this is not RADV's subgroup selection. */
   nir->info.min_subgroup_size = nir->info.max_subgroup_size = nir->info.api_subgroup_size = 32;
   nir_lower_system_values(nir);
   const nir_lower_compute_system_values_options sysvals = { .lower_local_invocation_index = true };
   nir_lower_compute_system_values(nir, &sysvals);
   bool progress = true;
   for (unsigned i = 0; i < 32 && progress; ++i) {
      progress = nir_opt_constant_folding(nir);
      progress |= nir_opt_algebraic(nir);
      progress |= nir_opt_copy_prop(nir);
      progress |= nir_opt_dce(nir);
      progress |= nir_opt_shrink_vectors(nir, true);
   }
   if (progress)
      return 2;
   nir_shader_gather_info(nir, impl);
   nir_validate_shader(nir, "restricted shader-info input");

   const struct ac_compiler_info ac = { .gfx_level = GFX11_5, .local_invocation_ids_packed = true };
   const struct radv_compiler_info compiler = { .ac = &ac };
   puts("[");
   for (unsigned indirect = 0; indirect < 2; ++indirect) {
      struct radv_shader_stage stage = { .stage = MESA_SHADER_COMPUTE };
      stage.key.indirect_bindable = indirect != 0;
      radv_nir_shader_info_init(stage.stage, MESA_SHADER_NONE, &stage.info);
      radv_nir_shader_info_pass(&compiler, nir, &stage.layout, &stage.key, NULL,
                               RADV_PIPELINE_COMPUTE, false, &stage.info);
      radv_declare_shader_args(&compiler, NULL, &stage, MESA_SHADER_NONE, NULL);
      const struct radv_shader_info *info = &stage.info;
      const struct radv_userdata_locations *loc = &stage.args.user_sgprs_locs;
      printf("{\"forced_indirect\":%d,\"set_mask\":%u,\"candidate_push_mask\":%" PRIu64
             ",\"actual_inline_mask\":%" PRIu64 ",\"push_constant_size\":%u,\"wave_size\":%u,"
             "\"workgroup_size\":%u,\"num_user_sgprs\":%u,\"direct_set_sgpr\":%d,"
             "\"indirect_table_sgpr\":%d,\"push_upload_sgpr\":%d,\"inline_push_sgpr\":%d,"
             "\"inline_push_count\":%u,\"dynamic_offsets\":%d,\"dynamic_offset_address\":%d,"
             "\"loads_push\":%d,\"can_inline_all\":%d}%s\n",
             info->force_indirect_descriptors, info->desc_set_used_mask, info->inline_push_constant_mask,
             stage.args.ac.inline_push_const_mask, info->push_constant_size, info->wave_size,
             info->workgroup_size, stage.args.num_user_sgprs, loc->descriptor_sets[0].sgpr_idx,
             loc->shader_data[AC_UD_INDIRECT_DESCRIPTORS].sgpr_idx, loc->shader_data[AC_UD_PUSH_CONSTANTS].sgpr_idx,
             loc->shader_data[AC_UD_INLINE_PUSH_CONSTANTS].sgpr_idx, loc->shader_data[AC_UD_INLINE_PUSH_CONSTANTS].num_sgprs,
             info->loads_dynamic_offsets, info->loads_dynamic_descriptors_offset_addr,
             info->loads_push_constants, info->can_inline_all_push_constants, indirect ? "" : ",");
   }
   puts("]");
   return 0;
}
