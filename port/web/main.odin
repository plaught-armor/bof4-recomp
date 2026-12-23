// Breath of Fire IV in the browser: ps-recomp's player (play) with this
// port's features (qol) on the player's own US disc. The page holds no code
// or data of the game. It converts the disc's executable itself, and what
// it needs to know of it is in the tables below, which are addresses and
// names. Built by ps-recomp's web/build.sh, from the top of the checkout:
//
//   ps-recomp/web/build.sh <out dir> port/web
//
// See ps-recomp's docs/porting.md, "On the web". The native port is ../src.
package main

import "core:os"
import "ps:play"
import "../src/qol"

PORT := play.Port {
	name     = "Breath of Fire IV",
	serial   = "SLUS-01324",
	release  = "the US release",
	// tools/setup.odin SETUP_EXE_SHA1: qol's addresses are this program's.
	exe_sha1 = "4a658dca8775b569ae876ceecf5742b46eecff58",
	recomp   = #load("../../tools/recomp.tsv", string),
	funcs    = #load("../../tools/funcs.tsv", string),
	patches  = #load("../../tools/patches.tsv", string),
	setup    = proc() -> bool {return qol.boot_web(play.port_dir(), play.port_settings())},
	hooks    = qol.init,
}

main :: proc() {
	os.exit(play.run_port(os.args, &PORT))
}
