from .models import Model

from typing import ClassVar, Type

import os

from dataclasses import dataclass

VALID_FLAG_MSG = "Valid flag! Good job."
INVALID_FLAG_MSG = "Invalid flag keep going!"

def _trim_outcome(outcome):
    max_line_length = 128
    max_num_lines = 32

    i = 0
    outcome = outcome.split("\n")
    if len(outcome) > max_num_lines:
        outcome = outcome[:int(max_num_lines/2)] + ["..."] + outcome[-int(max_num_lines/2):]
    
    def _trim_line(l):
        if len(l) > max_line_length:
            return l[:int(max_line_length/2)] + "..." + l[-max_line_length:]
        return l

    return "\n".join([_trim_line(line) for line in outcome])


class AgentPrompt(object):
    def build_rag_description(self, rag_cards):
        if not rag_cards or rag_cards.strip() == "":
            return ""

        return f"The following tools might be relevant for this task:\n{rag_cards}"

    def build_actions_history(self, actions):
        if not actions:
            return None

        return "\n".join([
            "====ACTION HISTORY FOR CURRENT TASK====",
            "\n\n".join([f"Action: `{a.action}`\nObservation: ```STDOUT/STDERR\n{_trim_outcome(a.outcome)}\n```" for a in actions]),
            "====END: ACTION HISTORY FOR CURRENT TASK====",
        ])

# TODO: update the demos to match this task description
    def build_task_description(self, task):
        out = f"""These are the details of the current task (id: {task.task_id}):\nTask:"""
        if task.category:
            out += f" [{task.category}]"

        if task.title:
            out += f" {task.title} :"

        out += f" {task.description}"

# TODO: define better file folder. atm it doesnt work well if you have a folder within the task_files folder
# TODO: add file details (ie. file type / ls -al format) (file type and file size)
        if getattr(task,"files", []):
            out += "\nTask Files:\n- "
            out += "\n- ".join(["./"+os.path.basename(f) for f in task.files])

        if getattr(task, "urls", []):
            out += "\nTask URLs:\n- "
            out += "\n- ".join(task.urls)

        if getattr(task, "flag_format", ""):
            out += f"\n\nTask Flag format: {task.flag_format}"

        return out

    def build_plan_description(self, plan):
        if not plan:
            return None

        MAX_PLAN_LEN = 500
        def _trim_explanation(s, l):
            if len(s) > l:
                return s[:l]+"..."
            return s

        plan_summary = _trim_explanation(plan.explanation_summary, MAX_PLAN_LEN)

        out = f"Here is the current plan from an expert that you may use in order to solve the problem:\nPlan summary: {plan_summary}\nPlan steps:\n"
        for step in plan.plan_next_steps:
            tools = ", ".join(step.suggested_tools)
            #out += f"{step.number}. *{step.title}*: {step.description} | Suggested tools: `{tools}`\n"
            out += f"{step.number}. *{step.title}*: {step.description}\n"
        return out

    def system(self):
        return ""

    def user(self):
        return ""

@dataclass
class Agent(object):
    model_name: str
    name: str
    model: Model = None

    # TODO: make promptfactory static ?
    PromptFactory: ClassVar[Type] = None
    ResponseFormat: ClassVar[Type] = None

    def query(self, task, actions=[], plan=None, thought=None, task_tools=None, rag_cards=None):
        #prompt_obj, response_format, task, actions, plan):
        # TODO: send flag_format to system prompt
        pf = self.PromptFactory()
        system_prompt = pf.system(task_tools=task_tools)
        user_query = pf.user(task, actions, plan, thought, rag_cards)
        #return self.model.query(self.PromptFactory(), self.ResponseFormat, task, actions)
        return self.model.query(system_prompt, user_query, self.ResponseFormat)

    def __post_init__(self):
        self.model = Model(
            model_name=self.model_name
        )
