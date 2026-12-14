#!/bin/bash
# Regression: every scenario with inline (R=1) and deferred (R=2) repair; prints only verdict lines.
cd "$(dirname "$0")"
for s in dup_grad_shiftd dup_grad_alt_d dup_grad_op dup_collection dup_collection_linked dup_all_objects_shiftd dup_all_objects_op copy_paste copy_paste_grad append_same_file link_same_file_then_nothing append_new_file dup_mesh dup_mesh_op fp_move_mesh fp_link_two_colls fp_rename fp_save_reload undo_dup_grad undo_dup_grad_sim undo_dup_all_sim undo_dup_coll; do
  for R in ${RS:-1 2}; do
    echo "## $s R=$R"; VX_REPAIR=$R ./run_spike_e.sh $s | grep -E "^(CHK|CHECK|REPAIR|RES|Trace|[A-Za-z]*Error)" | cut -c1-240
  done
done
for s in unrepaired_load_coll unrepaired_load_grad; do echo "## $s R=3"; VX_REPAIR=3 ./run_spike_e.sh $s | grep -E "^(CHK|CHECK|REPAIR|RES|Trace)" | cut -c1-240; done
