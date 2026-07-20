from core.llm import LLMProvider

class BaseAgent:
    # Keep the constructor argument name aligned with subclasses by using `role`.
    def __init__(self, name, role): 
        self.name = name
        self.role = role
        self.llm = LLMProvider()

    def run(self, input_text):
        raise NotImplementedError
