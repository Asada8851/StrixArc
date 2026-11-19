// SPDX-License-Identifier: MIT
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>

#include "ac_gpu_info.h"
#include "radv_pipeline.h"
#include "radv_shader.h"

#ifdef STRIX_PROBE_CROSS_WAVE
#define PROBE_THREADS 64
#else
#define PROBE_THREADS 32
#endif

#ifdef STRIX_PROBE_LOWER_ABI
#include "nir/ac_nir.h"
#include "nir/nir_builder.h"
#include "nir/radv_nir.h"
#include "radv_descriptor_set.h"

#ifdef STRIX_PROBE_BUFFER_FILL
static const nir_intrinsic_op buffer_ops[] = {
   nir_intrinsic_store_ssbo, nir_intrinsic_load_ubo, nir_intrinsic_load_ubo,
};
#elif defined(STRIX_PROBE_THREADGROUP)
static const nir_intrinsic_op buffer_ops[] = {
   nir_intrinsic_load_ssbo, nir_intrinsic_store_ssbo,
};
#else
static const nir_intrinsic_op buffer_ops[] = {
   nir_intrinsic_load_ssbo, nir_intrinsic_load_ssbo, nir_intrinsic_store_ssbo, nir_intrinsic_load_ubo,
};
#endif

static bool
is_op(nir_scalar s, nir_op op)
{
   return nir_def_instr(s.def)->type == nir_instr_type_alu && nir_scalar_alu_op(s) == op;
}

static bool
is_scalar_arg(nir_scalar s, struct ac_arg arg)
{
   return arg.used && nir_def_instr(s.def)->type == nir_instr_type_intrinsic &&
          nir_scalar_intrinsic_op(s) == nir_intrinsic_load_scalar_arg_amd &&
          nir_intrinsic_base(nir_def_as_intrinsic(s.def)) == arg.arg_index;
}

#ifdef STRIX_PROBE_CROSS_WAVE
static bool
is_constant(nir_scalar s, unsigned value)
{
   return nir_scalar_is_const(s) && nir_scalar_as_uint(s) == value;
}

/* Match the pinned lowering's 4 * min(lane [^ 32], 63). The probe
 * fixes the group to 64; the clamp does not change legal lane indices. */
static bool
check_shared_offset(nir_src src, struct ac_arg packed_lane, bool exchange)
{
   nir_scalar s = nir_scalar_chase_movs(nir_get_scalar(src.ssa, 0));
   if (!is_op(s, nir_op_ishl) || !is_constant(nir_scalar_chase_alu_src(s, 1), 2))
      return false;
   s = nir_scalar_chase_alu_src(s, 0);
   if (!is_op(s, nir_op_umin) || !is_constant(nir_scalar_chase_alu_src(s, 1), 63))
      return false;
   s = nir_scalar_chase_alu_src(s, 0);
   if (exchange) {
      if (!is_op(s, nir_op_ixor) || !is_constant(nir_scalar_chase_alu_src(s, 1), 32))
         return false;
      s = nir_scalar_chase_alu_src(s, 0);
   }
   return packed_lane.used && nir_def_instr(s.def)->type == nir_instr_type_intrinsic &&
          nir_scalar_intrinsic_op(s) == nir_intrinsic_load_vector_arg_amd &&
          nir_intrinsic_base(nir_def_as_intrinsic(s.def)) == packed_lane.arg_index;
}
#endif

static unsigned
push_dependencies(nir_scalar s, const struct ac_shader_args *args, unsigned depth)
{
   s = nir_scalar_chase_movs(s);
   if (!depth || nir_def_instr(s.def)->type == nir_instr_type_undef)
      return 16;
   for (unsigned i = 0; i < ARRAY_SIZE(buffer_ops); ++i)
      if (is_scalar_arg(s, args->inline_push_consts[i]))
         return 1u << i;
   if (!(is_op(s, nir_op_iadd) || is_op(s, nir_op_ushr) || is_op(s, nir_op_ishl)))
      return 0;
   return push_dependencies(nir_scalar_chase_alu_src(s, 0), args, depth - 1) |
          push_dependencies(nir_scalar_chase_alu_src(s, 1), args, depth - 1);
}

static int
record_binding(const nir_intrinsic_instr *desc, const struct radv_shader_stage *stage, uint32_t address_hi)
{
   nir_scalar addr = nir_scalar_chase_movs(nir_get_scalar(desc->src[0].ssa, 0));
   if (!is_op(addr, nir_op_iadd))
      return -1;
   nir_scalar base = nir_scalar_chase_alu_src(addr, 0);
   nir_scalar offset = nir_scalar_chase_alu_src(addr, 1);
   if (is_op(offset, nir_op_u2u64))
      offset = nir_scalar_chase_alu_src(offset, 0);
   if (!nir_scalar_is_const(offset) || !is_op(base, nir_op_pack_64_2x32_split))
      return -1;
   uint64_t bytes = nir_scalar_as_uint(offset);
   if (bytes >= ARRAY_SIZE(buffer_ops) * RADV_BUFFER_DESC_SIZE || bytes % RADV_BUFFER_DESC_SIZE)
      return -1;
   nir_scalar hi = nir_scalar_chase_alu_src(base, 1);
   if (!nir_scalar_is_const(hi) || nir_scalar_as_uint(hi) != address_hi)
      return -1;
   nir_scalar lo = nir_scalar_chase_alu_src(base, 0);
   if (stage->info.force_indirect_descriptors) {
      if (nir_def_instr(lo.def)->type != nir_instr_type_intrinsic ||
          nir_scalar_intrinsic_op(lo) != nir_intrinsic_load_global ||
          lo.def->num_components != 1 || lo.def->bit_size != 32)
         return -1;
      const nir_intrinsic_instr *table = nir_def_as_intrinsic(lo.def);
      if (!(nir_intrinsic_access(table) & ACCESS_SMEM_AMD))
         return -1;
      base = nir_scalar_chase_movs(nir_get_scalar(table->src[0].ssa, 0));
      if (!is_op(base, nir_op_iadd) || !nir_scalar_is_zero(nir_scalar_chase_alu_src(base, 1)))
         return -1;
      base = nir_scalar_chase_alu_src(base, 0);
      if (!is_op(base, nir_op_pack_64_2x32_split))
         return -1;
      hi = nir_scalar_chase_alu_src(base, 1);
      if (!nir_scalar_is_const(hi) || nir_scalar_as_uint(hi) != address_hi)
         return -1;
      lo = nir_scalar_chase_alu_src(base, 0);
   }
   return is_scalar_arg(lo, stage->args.descriptors[0]) ? bytes / RADV_BUFFER_DESC_SIZE : -1;
}

static bool
check_lowered_io(nir_shader *nir, const struct radv_shader_stage *stage, uint32_t address_hi)
{
   unsigned pointers = 0, records = 0;
   unsigned inline_seen = 0, bindings_seen = 0;
#ifdef STRIX_PROBE_BUFFER_FILL
   const nir_def *fill_value = NULL, *stored_value = NULL, *count_value = NULL;
   nir_scalar bound = {0};
#endif
#ifdef STRIX_PROBE_THREADGROUP
   unsigned phase = 0;
   const nir_block *shared_block = NULL;
   const nir_def *input_value = NULL, *shared_value = NULL;
#endif
   const struct ac_shader_args *args = &stage->args.ac;
   nir_foreach_block(block, nir_shader_get_entrypoint(nir)) {
      nir_foreach_instr(instr, block) {
         if (instr->type != nir_instr_type_intrinsic)
            continue;
         const nir_intrinsic_instr *in = nir_instr_as_intrinsic(instr);
         unsigned descriptor_src;
         switch (in->intrinsic) {
#ifdef STRIX_PROBE_THREADGROUP
         case nir_intrinsic_store_shared:
            if (phase != 0 || !input_value || block->cf_node.parent->type != nir_cf_node_function ||
                nir_scalar_chase_movs(nir_get_scalar(in->src[0].ssa, 0)).def != input_value)
               return false;
#ifdef STRIX_PROBE_CROSS_WAVE
            if (in->src[0].ssa->bit_size != 32 || in->src[0].ssa->num_components != 1 ||
                nir_intrinsic_base(in) || nir_intrinsic_write_mask(in) != 1 ||
                !check_shared_offset(in->src[1], args->local_invocation_ids_packed, false))
               return false;
#endif
            phase = 1;
            shared_block = block;
            continue;
         case nir_intrinsic_barrier:
            if (phase != 1 || shared_block != block || nir_intrinsic_execution_scope(in) != SCOPE_WORKGROUP ||
                nir_intrinsic_memory_scope(in) != SCOPE_WORKGROUP ||
                nir_intrinsic_memory_modes(in) != nir_var_mem_shared ||
                nir_intrinsic_memory_semantics(in) != (NIR_MEMORY_ACQUIRE | NIR_MEMORY_RELEASE))
               return false;
            phase = 2;
            continue;
         case nir_intrinsic_load_shared:
            if (phase != 2 || shared_block != block || in->def.num_components != 1 || in->def.bit_size != 32)
               return false;
#ifdef STRIX_PROBE_CROSS_WAVE
            if (nir_intrinsic_base(in) || !check_shared_offset(in->src[0], args->local_invocation_ids_packed, true))
               return false;
#endif
            shared_value = &in->def;
            phase = 3;
            continue;
#endif
         case nir_intrinsic_load_ubo:
         case nir_intrinsic_load_ssbo: descriptor_src = 0; break;
         case nir_intrinsic_store_ssbo: descriptor_src = 1; break;
         case nir_intrinsic_load_global:
            if (nir_intrinsic_access(in) & ACCESS_SMEM_AMD) {
               if (in->def.num_components == 1 && in->def.bit_size == 32)
                  ++pointers;
               else if (in->def.num_components == 4 && in->def.bit_size == 32)
                  ++records;
               else
                  return false;
            }
            continue;
         case nir_intrinsic_vulkan_resource_index:
         case nir_intrinsic_vulkan_resource_reindex:
         case nir_intrinsic_load_vulkan_descriptor:
         case nir_intrinsic_load_push_constant:
         case nir_intrinsic_load_user_data_amd:
         case nir_intrinsic_load_workgroup_id:
         case nir_intrinsic_load_local_invocation_id:
            return false;
         case nir_intrinsic_load_scalar_arg_amd: {
            unsigned index = nir_intrinsic_base(in);
            if (index >= args->arg_count || args->args[index].file != AC_ARG_SGPR)
               return false;
            for (unsigned i = 0; i < ARRAY_SIZE(buffer_ops); ++i)
               if (args->inline_push_consts[i].used && args->inline_push_consts[i].arg_index == index)
                  inline_seen |= 1u << i;
            continue;
         }
         default:
            continue;
         }
         nir_def *def = in->src[descriptor_src].ssa;
         if (nir_def_instr(def)->type != nir_instr_type_intrinsic)
            return false;
         const nir_intrinsic_instr *desc = nir_def_as_intrinsic(def);
         if (desc->intrinsic != nir_intrinsic_load_global || def->num_components != 4 || def->bit_size != 32 ||
             !(nir_intrinsic_access(desc) & ACCESS_SMEM_AMD))
            return false;
         const int binding = record_binding(desc, stage, address_hi);
         if (binding < 0 || (bindings_seen & (1u << binding)) ||
             in->intrinsic != buffer_ops[binding] ||
             push_dependencies(nir_get_scalar(in->src[descriptor_src + 1].ssa, 0), args, 32) != (1u << binding))
            return false;
         bindings_seen |= 1u << binding;
#ifdef STRIX_PROBE_THREADGROUP
         if (binding == 0)
            input_value = &in->def;
         else if (phase != 3 || nir_scalar_chase_movs(nir_get_scalar(in->src[0].ssa, 0)).def != shared_value)
            return false;
#endif
#ifdef STRIX_PROBE_BUFFER_FILL
         if (binding == 1)
            fill_value = &in->def;
         if (binding == 2)
            count_value = &in->def;
         if (binding == 0) {
            stored_value = nir_scalar_chase_movs(nir_get_scalar(in->src[0].ssa, 0)).def;
            nir_cf_node *parent = block->cf_node.parent;
            if (parent->type != nir_cf_node_if)
               return false;
            nir_if *guard = nir_cf_node_as_if(parent);
            nir_scalar condition = nir_scalar_chase_movs(nir_get_scalar(guard->condition.ssa, 0));
            if (nir_if_first_then_block(guard) != block || !is_op(condition, nir_op_ult))
               return false;
            bound = nir_scalar_chase_alu_src(condition, 1);
         }
#endif
      }
   }
#ifdef STRIX_PROBE_THREADGROUP
   if (phase != 3 || nir->info.shared_size != PROBE_THREADS * sizeof(uint32_t))
      return false;
#endif
#ifdef STRIX_PROBE_BUFFER_FILL
   if (!fill_value || fill_value != stored_value || !count_value || bound.def != count_value)
      return false;
#endif
   const unsigned count = ARRAY_SIZE(buffer_ops), mask = (1u << count) - 1;
   return records == count && inline_seen == mask && bindings_seen == mask &&
          pointers == (stage->info.force_indirect_descriptors ? count : 0);
}

static bool
lower_abi(nir_shader *nir, const struct radv_compiler_info *compiler, struct radv_shader_stage *stage)
{
   const unsigned count = ARRAY_SIZE(buffer_ops);
   struct radv_descriptor_set_layout *set = calloc(1, sizeof(*set) + count * sizeof(set->binding[0]));
   if (!set)
      return false;
   set->binding_count = count;
   set->size = count * RADV_BUFFER_DESC_SIZE;
   for (unsigned b = 0; b < count; ++b) {
      set->binding[b].type = buffer_ops[b] == nir_intrinsic_load_ubo ?
                            VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER : VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
      set->binding[b].array_size = 1;
      set->binding[b].offset = b * RADV_BUFFER_DESC_SIZE;
      set->binding[b].size = RADV_BUFFER_DESC_SIZE;
   }
   stage->layout.num_sets = 1;
   stage->layout.set[0].layout = set;
   stage->nir = nir;
   stage->info.user_sgprs_locs = stage->args.user_sgprs_locs;
   stage->info.inline_push_constant_mask = stage->args.ac.inline_push_const_mask;
   const bool lowered = radv_nir_lower_descriptors(nir, compiler, stage);
   const ac_nir_lower_intrinsics_to_args_options options = {
      .gfx_level = compiler->ac->gfx_level,
      .hw_stage = AC_HW_COMPUTE_SHADER,
      .wave_size = stage->info.wave_size,
      .workgroup_size = stage->info.workgroup_size,
   };
   ac_nir_lower_intrinsics_to_args(nir, &stage->args.ac, &options);
   radv_nir_lower_abi(nir, compiler->ac->gfx_level, stage, NULL, compiler->hw.address32_hi);
   nir_opt_constant_folding(nir);
   nir_opt_dce(nir);
   nir_validate_shader(nir, "restricted descriptor and ABI lowering");
   stage->layout.set[0].layout = NULL;
   free(set);
   if (!lowered || !check_lowered_io(nir, stage, compiler->hw.address32_hi) ||
       check_lowered_io(nir, stage, compiler->hw.address32_hi ^ 1u)) {
      fputs("descriptor/inline-push SSA contract check failed\n", stderr);
#ifdef STRIX_PROBE_THREADGROUP
      nir_print_shader(nir, stderr);
#endif
      return false;
   }
   return true;
}
#endif

#ifdef STRIX_PROBE_ACO
#include "aco_interface.h"
#include "radv_aco_shader_info.h"

struct captured_code {
   struct ac_shader_config config;
   uint32_t words[4096];
   unsigned calls, code_dw, exec_bytes, wave_size;
};

static void
capture_code(void **data, const aco_callback_params *p)
{
   struct captured_code *out = *data;
   if (++out->calls != 1 || !p->code || !p->code_dw || p->code_dw > ARRAY_SIZE(out->words) ||
       !p->exec_size || p->exec_size % 4 || p->exec_size > p->code_dw * 4 ||
       p->num_symbols || p->constants_size)
      return;
   memcpy(out->words, p->code, p->code_dw * sizeof(uint32_t));
   out->config = p->config;
   out->wave_size = p->wave_size;
   out->code_dw = p->code_dw;
   out->exec_bytes = p->exec_size;
}

static bool
compile_aco(nir_shader *nir, struct radv_shader_stage *stage, const struct radv_compiler_info *compiler)
{
   enum amd_gfx_level gfx = compiler->ac->gfx_level;
   nir_lower_returns(nir);
   nir_opt_copy_prop(nir);
   nir_opt_cse(nir);
   ac_nir_lower_mem_access_bit_sizes(nir, gfx, false);
   ac_nir_lower_global_access(nir, gfx);
   nir_lower_int64(nir);
   radv_optimize_nir_algebraic(nir, true, true, gfx);
   nir_lower_alu_width(nir, ac_nir_opt_vectorize_cb, &gfx);
   nir_lower_load_const_to_scalar(nir);
   nir_opt_copy_prop(nir);
   nir_opt_dce(nir);
   nir_validate_shader(nir, "restricted ACO input");
   nir_foreach_block(block, nir_shader_get_entrypoint(nir)) {
      nir_foreach_instr(instr, block) {
         if ((instr->type == nir_instr_type_jump && nir_instr_as_jump(instr)->type == nir_jump_return) ||
             (instr->type == nir_instr_type_intrinsic &&
              nir_instr_as_intrinsic(instr)->intrinsic == nir_intrinsic_load_global) ||
             (instr->type == nir_instr_type_alu && nir_instr_as_alu(instr)->op == nir_op_u2u64) ||
             (instr->type == nir_instr_type_load_const && nir_instr_as_load_const(instr)->def.num_components != 1)) {
            fputs("unsupported instruction remains before ACO\n", stderr);
            return false;
         }
      }
   }
   stage->info.nir_shared_size = nir->info.shared_size;
   struct aco_shader_info info = {0};
   radv_aco_convert_shader_info(&info, &stage->info, &stage->args, compiler);
   const struct aco_compiler_options options = {
      .gfx_level = gfx, .family = compiler->debug.family, .compiler_info = compiler->ac,
      .address32_hi = compiler->hw.address32_hi, .wgp_mode = !info.lds_size,
   };
   struct captured_code result = {0};
   void *ctx = &result;
#ifdef STRIX_PROBE_POSTPROCESS
   nir_shader *reference = nir_shader_clone(nir, nir);
   if (!reference)
      return false;
#endif
   aco_compile_shader(&options, &info, 1, &nir, &stage->args.ac, capture_code, &ctx);
   if (result.calls != 1 || !result.code_dw || result.wave_size != 32)
      return false;
   const struct ac_shader_config *c = &result.config;
#ifdef STRIX_PROBE_POSTPROCESS
   stage->nir = reference;
   struct radv_shader_binary *binary = radv_shader_nir_to_asm(compiler, stage, &reference, 1, NULL);
   if (!binary || binary->type != RADV_BINARY_TYPE_LEGACY) {
      free(binary);
      return false;
   }
   const struct radv_shader_binary_legacy *bin = (const void *)binary;
   const struct ac_shader_config post = binary->config;
   bool identical = bin->code_size == result.code_dw * 4 && bin->exec_size == result.exec_bytes &&
                    !bin->stats_size && !bin->symbols_size && binary->info.wave_size == result.wave_size &&
                    !memcmp(bin->data, result.words, bin->code_size);
   free(binary);
   if (!identical) {
      fputs("same-NIR ACO and RADV code differs\n", stderr);
      return false;
   }
   printf("{\"radv_postprocessed\":{\"rsrc1\":%u,\"rsrc2\":%u,\"rsrc3\":%u,\"vgprs\":%u,\"sgprs\":%u,"
          "\"lds_bytes\":%u,\"scratch_bytes_per_wave\":%u,\"wgp_mode\":%s,\"float_mode\":%u,"
          "\"mem_ordered\":%u,\"shared_vgprs\":%u,\"instruction_prefetch_distance\":%u},\"same_code\":true,"
          "\"input_sgprs\":%u,\"input_vgprs\":%u,\"raw_rsrc\":[%u,%u,%u],\"aco\":",
          post.rsrc1, post.rsrc2, post.rsrc3, post.num_vgprs, post.num_sgprs, post.lds_size,
          post.scratch_bytes_per_wave, post.wgp_mode ? "true" : "false", post.float_mode, (unsigned)post.mem_ordered,
          post.num_shared_vgprs, (unsigned)compiler->hw.instr_prefetch_distance,
          stage->args.ac.num_sgprs_used, stage->args.ac.num_vgprs_used, c->rsrc1, c->rsrc2, c->rsrc3);
#endif
   printf("{\"wave_size\":%u,\"code_dw\":%u,\"exec_bytes\":%u,\"sgprs\":%u,\"vgprs\":%u,"
          "\"lds_bytes\":%u,\"scratch_bytes_per_wave\":%u,\"wgp_mode\":%s,\"symbols\":0,\"constant_bytes\":0,"
          "\"float_mode\":%u,\"mem_ordered\":%u,\"shared_vgprs\":%u,"
          "\"user_sgprs\":%u,\"inline_push_mask\":%" PRIu64 ",\"set0_sgpr\":%d,\"machine_code_hex\":\"",
          result.wave_size, result.code_dw, result.exec_bytes, c->num_sgprs, c->num_vgprs, c->lds_size,
          c->scratch_bytes_per_wave, c->wgp_mode ? "true" : "false", c->float_mode,
          (unsigned)c->mem_ordered, c->num_shared_vgprs, stage->args.num_user_sgprs,
          stage->args.ac.inline_push_const_mask, stage->args.user_sgprs_locs.descriptor_sets[0].sgpr_idx);
   for (unsigned i = 0; i < result.code_dw; ++i)
      for (unsigned byte = 0; byte < 4; ++byte)
         printf("%02x", (result.words[i] >> (8 * byte)) & 0xff);
   puts("\"}");
#ifdef STRIX_PROBE_POSTPROCESS
   puts("}");
#endif
   return true;
}
#endif

int strix_probe_shader_info(nir_shader *nir);

#ifdef STRIX_PROBE_THREADGROUP
static void
shared_type_info(const struct glsl_type *type, unsigned *size, unsigned *alignment)
{
   assert(glsl_type_is_vector_or_scalar(type));
   *alignment = glsl_type_is_boolean(type) ? 4 : glsl_get_bit_size(type) / 8;
   *size = *alignment * glsl_get_vector_elements(type);
}
#endif

int
strix_probe_shader_info(nir_shader *nir)
{
   if (nir->info.stage != MESA_SHADER_COMPUTE || nir->info.workgroup_size_variable ||
       nir->info.workgroup_size[0] != PROBE_THREADS || nir->info.workgroup_size[1] != 1 ||
       nir->info.workgroup_size[2] != 1 || !exec_list_is_singular(&nir->functions))
      return 2;
   nir_function_impl *impl = nir_shader_get_entrypoint(nir);
   if (!impl)
      return 2;

#ifdef STRIX_PROBE_ACO
   struct radeon_info gpu = { .family = CHIP_STRIX1, .gfx_level = GFX11_5, .has_graphics = true };
   ac_fill_compiler_info(&gpu, NULL, false);
   const struct radv_compiler_info compiler = { .ac = &gpu.compiler_info, .debug.family = CHIP_STRIX1 };
   nir_shader_compiler_options nir_options = {0};
   ac_nir_set_options(compiler.ac, false, &nir_options);
   nir->options = &nir_options;
#else
   const struct ac_compiler_info ac = { .gfx_level = GFX11_5, .local_invocation_ids_packed = true };
   const struct radv_compiler_info compiler = { .ac = &ac };
#endif

   /* Select wave32 for the experiment; this is not RADV's subgroup selection. */
   nir->info.min_subgroup_size = nir->info.max_subgroup_size = nir->info.api_subgroup_size = 32;
   nir_lower_system_values(nir);
   const nir_lower_compute_system_values_options sysvals = { .lower_local_invocation_index = true };
   nir_lower_compute_system_values(nir, &sysvals);
#ifdef STRIX_PROBE_THREADGROUP
   /* Keep LDS, rather than applying RADV's optional subgroup-shuffle rewrite. */
   nir_lower_vars_to_explicit_types(nir, nir_var_mem_shared, shared_type_info);
   nir_lower_explicit_io(nir, nir_var_mem_shared, nir_address_format_32bit_offset);
#endif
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

#ifndef STRIX_PROBE_LOWER_ABI
   puts("[");
#endif
   for (unsigned indirect = 0; indirect < 2; ++indirect) {
      struct radv_shader_stage stage = { .stage = MESA_SHADER_COMPUTE };
      stage.key.indirect_bindable = indirect != 0;
      radv_nir_shader_info_init(stage.stage, MESA_SHADER_NONE, &stage.info);
      radv_nir_shader_info_pass(&compiler, nir, &stage.layout, &stage.key, NULL,
                               RADV_PIPELINE_COMPUTE, false, &stage.info);
      radv_declare_shader_args(&compiler, NULL, &stage, MESA_SHADER_NONE, NULL);
#ifdef STRIX_PROBE_LOWER_ABI
      nir_shader *variant = nir_shader_clone(NULL, nir);
      if (!lower_abi(variant, &compiler, &stage)) {
         ralloc_free(variant);
         return 2;
      }
#ifdef STRIX_PROBE_ACO
      bool compiled = compile_aco(variant, &stage, &compiler);
      ralloc_free(variant);
      return compiled ? 0 : 2; /* First codegen probe: direct only. */
#else
      printf("=== %s ===\n", indirect ? "forced_indirect" : "direct");
      nir_print_shader(variant, stdout);
      ralloc_free(variant);
#endif
#else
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
#endif
   }
#ifndef STRIX_PROBE_LOWER_ABI
   puts("]");
#endif
   return 0;
}
