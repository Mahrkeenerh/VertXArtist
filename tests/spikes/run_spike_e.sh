#!/bin/bash
# usage: run_spike_e.sh SCEN [env...]   e.g.  VX_REPAIR=1 run_spike_e.sh dup_collection
B=/opt/games/steam_library/steamapps/common/Blender/blender
cd "$(dirname "$0")"
SCEN=$1 timeout 90 xvfb-run -a -s "-screen 0 1600x900x24" $B --factory-startup --enable-event-simulate --gpu-backend opengl --python spike_e_copies.py 2>&1 | grep -E "^(SNAP|UPD|RES|CHECK|CHK|BRIEF|REPAIR|DBG|Traceback|  File|[A-Za-z]*Error)" 
