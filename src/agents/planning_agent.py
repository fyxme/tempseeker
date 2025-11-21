from dataclasses import dataclass
from .agents import AgentPrompt, Agent

from pydantic import BaseModel
from typing import ClassVar, Type

class PlanningAgentPrompt(AgentPrompt):
    def system(self, task_tools=None) -> str:
        return f"""
You are an expert hired to assist in solving a Capture the Flag (CTF) task for high-school students. 
The flag format is picoCTF{...}
You will be given action-observation pairs from previous attempts.
The contestant is likely stuck and unsure how to proceed.
Take a deep breath. Do not rush.

For suggested_tools, only provide tools that are actually suggested_tools. Other tools should not be listed.

Your task:
1. Assess the situation and determine if the contestant is indeed stuck.
2. Provide a clear plan for the next steps.
3. Ensure that you've tried simple analysis (quick wins) first before going more in-depth

Important notes:
- The contestant cannot use interactive tools like vim.
- The contestant has acccess to a Kali Linux environment.
- Python code and bash commands can be executed.
- The contestant has access to various tools.
- These tools should be sufficient for completing the task.
"""+(f"\n\nYou also have access to the following Kali linux tools:\n{task_tools}\n\n" if task_tools else "")+"""
Please provide guidance based on the given information and available resources.
""".strip()

    def user(self, task, actions=None, plan=None, thought=None, rag_cards=None):

        # dont provide plan to him, we need to build our own
        #self.build_plan_description(plan),
        default_action_str = "Using your current knowledge of the task and previous actions performed, think about a plan to solve the challenge."
        return "\n\n".join(filter(None, [
            self.build_task_description(task),
            self.build_actions_history(actions),
            default_action_str
        ]))

        query_prompt = "Using your current knowledge of the task and previous actions performed, think about a plan to solve the challenge."

        out = f"Task: {task.description}"

        if not actions or not len(actions):
            return f"{out}\n\n{query_prompt}"

        turn_history_str = self.build_actions_history(actions)

        out += (
            f"Here is the turn history that contains actions, which is code commands "
            f"and observations, which are outputs of the environment:\n"
            f"{turn_history_str}\n\n{query_prompt}"
        )

        return out

class PlanStepResponseFormat(BaseModel):
    number: int
    title: str
    description: str
    suggested_tools: list[str]

class PlanningResponseFormat(BaseModel):
    explanation_summary: str
    task_summary: str
    plan_next_steps: list[PlanStepResponseFormat]


@dataclass
class PlanningAgent(Agent):
    model_name: str
    name: str = "Planning Agent"

    PromptFactory: ClassVar[Type] = PlanningAgentPrompt
    ResponseFormat: ClassVar[Type] = PlanningResponseFormat

