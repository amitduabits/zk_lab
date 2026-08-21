-- Fixture: must PASS *with* axioms. Classical reasoning pulls in Lean's own
-- foundation, and the point of this fixture is that those three are permitted
-- while anything else is not. Without it, PASS is only ever observed on a
-- target that depends on no axioms at all, which is the easy case.
theorem excluded_middle_holds (p : Prop) : p ∨ ¬p := Classical.em p
