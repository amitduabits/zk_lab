(* Fixture: the axiom here must be reconciled against the claim's assumption[].
   Undeclared, it is a FAIL; declared, it is the assumption the theorem rests on. *)
require import AllCore.

axiom dlog_hard : forall (x : int), x = x.

lemma leans_on_axiom (x : int) : x = x.
proof. apply dlog_hard. qed.
