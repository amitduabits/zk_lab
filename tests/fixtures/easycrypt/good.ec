(* Fixture: must PASS. No axiom in scope, no admit. *)
require import AllCore.

lemma int_refl (x : int) : x = x.
proof. trivial. qed.
