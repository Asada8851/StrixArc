// SPDX-License-Identifier: MIT
/* Exercise RADV's allocator on synthetic shader-info inputs, not compiled shaders. */
#include <inttypes.h>
#include <stdio.h>

#include "ac_gpu_info.h"
#include "radv_shader.h"

static void
location(const struct radv_userdata_info *loc)
{
   printf("[%d,%u]", loc->sgpr_idx, loc->num_sgprs);
}

static bool
is_sgpr(const struct ac_shader_args *args, struct ac_arg arg, enum ac_arg_type type, unsigned offset)
{
   return arg.used && arg.arg_index < args->arg_count && args->args[arg.arg_index].file == AC_ARG_SGPR &&
          args->args[arg.arg_index].type == type && args->args[arg.arg_index].offset == offset &&
          args->args[arg.arg_index].size == 1;
}

static void
scenario(bool indirect, bool inline_all)
{
   const struct ac_compiler_info ac = {
      .gfx_level = GFX11_5,
      .local_invocation_ids_packed = true,
   };
   const struct radv_compiler_info compiler = { .ac = &ac };
   struct radv_shader_stage stage = {
      .stage = MESA_SHADER_COMPUTE,
      .info = {
         .stage = MESA_SHADER_COMPUTE,
         .desc_set_used_mask = 1,
         .loads_push_constants = true,
         .can_inline_all_push_constants = inline_all,
         .inline_push_constant_mask = UINT64_C(0xf00),
         .force_indirect_descriptors = indirect,
      },
   };
   radv_declare_shader_args(&compiler, NULL, &stage, MESA_SHADER_NONE, NULL);
   const struct radv_userdata_locations *loc = &stage.args.user_sgprs_locs;
   printf("{\"descriptor_sets_enabled\":%u,\"num_user_sgprs\":%u,\"inline_push_mask\":%" PRIu64,
          loc->descriptor_sets_enabled, stage.args.num_user_sgprs, stage.args.ac.inline_push_const_mask);
   printf(",\"direct_set_0\":");
   location(&loc->descriptor_sets[0]);
   printf(",\"indirect_table\":");
   location(&loc->shader_data[AC_UD_INDIRECT_DESCRIPTORS]);
   printf(",\"push_upload\":");
   location(&loc->shader_data[AC_UD_PUSH_CONSTANTS]);
   printf(",\"inline_push\":");
   location(&loc->shader_data[AC_UD_INLINE_PUSH_CONSTANTS]);
   printf(",\"dynamic_descriptors\":");
   location(&loc->shader_data[AC_UD_DYNAMIC_DESCRIPTORS]);
   printf(",\"dynamic_offset_address\":");
   location(&loc->shader_data[AC_UD_DYNAMIC_DESCRIPTORS_OFFSET_ADDR]);
   bool ac_arg_types_match = is_sgpr(&stage.args.ac, stage.args.descriptors[0], AC_ARG_CONST_ADDR, 0);
   for (unsigned i = 0; i < 4; ++i)
      ac_arg_types_match &= is_sgpr(&stage.args.ac, stage.args.ac.inline_push_consts[i], AC_ARG_VALUE,
                                    (inline_all ? 1 : 2) + i);
   ac_arg_types_match &= inline_all ? !stage.args.ac.push_constants.used :
                         is_sgpr(&stage.args.ac, stage.args.ac.push_constants, AC_ARG_CONST_ADDR, 1);
   printf(",\"ac_arg_types_match\":%s", ac_arg_types_match ? "true" : "false");
   printf("}");
}

int
main(void)
{
   printf("{\"direct\":");
   scenario(false, true);
   printf(",\"forced_indirect\":");
   scenario(true, true);
   printf(",\"requires_push_upload\":");
   scenario(false, false);
   puts("}");
   return 0;
}
