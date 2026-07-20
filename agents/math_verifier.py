from agents.base import BaseAgent

class MathVerifierAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            name="MathVerifier",
            role=(
                "An extremely rigorous, even uncompromising mathematical physicist who is "
                "responsible for reviewing the formal logic of theoretical hypotheses. Even "
                "small gaps in symbol definitions or derivations are unacceptable."
            ),
        )

    def verify(self, hypothesis):
        """Review a hypothesis for mathematical formalization quality."""
        prompt = f"""
        TASK:
        You are the "Math Firewall". Review the following scientific hypothesis for mathematical rigor and formal consistency.
        
        HYPOTHESIS:
        {hypothesis}
        
        CHECKLIST:
        1. **Variable Definition**: Are all symbols ($H, \psi, \omega, etc.$) explicitly defined?
        2. **Dimensional Analysis**: Do the equations make dimensional sense? (LHS units == RHS units?)
        3. **Logical Flow**: Is the derivation step-by-step? Are there "Hand-waving" steps?
        4. **Boundary Conditions**: Are limits defined? (e.g., $t \to \infty$, Boundary Value Problem).
        
        5. **NUMERICAL STABILITY (Static Check)**:
           - **Singularities**: Are there terms like $1/r$ or $1/|x|$ without regularization (e.g., $\epsilon$)?
           - **Exploding Gradients**: Are there recursive exponents or unbound updates?
           - **Loss Landscape**: Is the objective function bounded from below?
           - **Inversion**: Does it require inverting large matrices ($O(N^3)$)?

        OUTPUT FORMAT (Markdown):
        # Mathematical Verification Report
        * **Status**: [PASS / PASS WITH WARNINGS / FAIL]
        * **Undefined Symbols**: [List them]
        * **Dimensional Issues**: [List them]
        * **Numerical Stability Risks**: [List potential singularities or explosions]
        * **Logical Gaps**: [Describe where the math is fuzzy]
        * **Refinement Suggestions**: [Concrete mathematical fixes, e.g., "Add regularization term $+\epsilon$ to denominator"]
        """
        return self.llm.chat(self.role, prompt, temperature=0.1)
