(* Fixture: must PASS. Proved outright, closed under the global context. *)
Theorem plus_zero_right : forall n : nat, n + 0 = n.
Proof.
  induction n as [| n IH]; simpl.
  - reflexivity.
  - rewrite IH. reflexivity.
Qed.
