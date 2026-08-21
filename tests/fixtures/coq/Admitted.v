(* Fixture: must FAIL. Admitted, so Print Assumptions reports it as an axiom. *)
Theorem plus_zero_right_admitted : forall n : nat, n + 0 = n.
Proof.
Admitted.
