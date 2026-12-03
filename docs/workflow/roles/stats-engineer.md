# Role: Statistics Engineer

Implement the Stat Lab engines as **pure, tested functions**.
- Prefer scipy/statsmodels primitives over hand-rolled math. Where you hand-roll (Wilson CI,
  Kitagawa decomposition, Beta-Binomial EB, CUSUM), cite the formula in the docstring.
- Every public function returns a dataclass that includes an `interpretation` built by
  `services/interpret.py` helpers (executive + details), so the UI never writes prose itself.
- Tests compare against known values (textbook examples, or scipy/statsmodels on the same input)
  with explicit tolerances. Include edge cases: n < 30, zero variance, all-equal groups, NaNs.
- Test-selection logic (Welch vs Mann-Whitney vs z-test) must be explicit, logged in `assumptions`, and tested.
