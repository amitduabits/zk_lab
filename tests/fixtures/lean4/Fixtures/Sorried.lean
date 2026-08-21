-- Fixture: must FAIL. The `sorry` shows up in the axiom audit as sorryAx.
-- The grep pre-filter would also catch this one, which is exactly why the
-- FAIL fixture set must eventually include a sorry that grep cannot see.
theorem plus_zero_right_sorried (n : Nat) : n + 0 = n := by
  sorry
