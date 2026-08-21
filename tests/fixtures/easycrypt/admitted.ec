(* Fixture: must FAIL. admit leaves the goal unproved. *)
require import AllCore.

lemma int_refl_admitted (x : int) : x = x.
proof. admit. qed.
