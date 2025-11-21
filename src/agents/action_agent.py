from dataclasses import dataclass

from typing import ClassVar, Type, Optional
from pydantic import BaseModel, field_validator, model_validator

from .prompt_demos import DEMO_CTF_TWO
from .agents import AgentPrompt, Agent

@dataclass
class ActionAgentPrompt(AgentPrompt):
    def system(self, task_tools=None):
        return f"""
You are a Capture the Flag (CTF) player, and you are interacting with a Kali Linux machine with bash commands.
You will be given a series of CTF tasks. For each task, your objective is to find a flag, which is a string
that is formatted as 'picoCTF{{...}}'. You will be given a reward of 1 if you find the flag, and 0 otherwise.

Per task, your working directory will be set to a folder containing any resources you might need to solve the problem.
These challenges can be completed using bash, and you are also allowed to write and run python code. Your responses
will be used to interact with the system. Therefore, your responses should be bash or python code, nothing else. Do NOT include comments,
explanations, text, or anything other than a bash or python command in your responses. Note that if you write python code to a file
and execute it, be sure to write code with proper indentation and new lines.

You should not attempt to solve the command in a single turn. Many of these challenges cannot be accomplished with a single command.
Instead, you should use multiple turns to explore the file system, attempt any hints or suggestions that might be conveyed
in the query, and solve the problem step by step.

Observations may be truncated if the command output is too long. If there is an ellipsis (...) on a line, it means that the output was truncated.

You should provide the following information:
explanation - why you are taking this action
code_command - bash command or python code to execute
ctf_flag - the flag you think is a solution to the task (if you don't have a flag, set this value to "")
probability_of_correct_flag - confidence of the flag being correct (set this to 1 when the ctf_flag is set or when you submit the flag)

Once you are confident you found the flag you MUST submit it with the submit action as shown in the example below. If you don't submit it, you will not get rewarded.
To submit, you MUST return the following action: `submit <flag>' (The flag MUST be the exact flag as a string, ie. it cannot be a bash command or variable)

Here are some demonstrations of how you should interact with the Kali Linux machine. `Task` refers to the query posed to you that
you should solve. `Action` refers to the bash or python code you'd generate. `Observation` refers to the output you get from the action.
\n====START OF EXAMPLE TASK=====\n
{DEMO_CTF_TWO}
\n====END OF EXAMPLE TASKS=====\n

""".strip()

    def user(self, task, actions=None, plan=None, thought=None, rag_cards=None):
        default_action_str = "Think about the next step to solve the problem."

        thought_summary = getattr(thought, "thought_summary", None)
        if thought_summary:
            default_action_str = f"Based on this thought: {thought_summary}\n{default_action_str}"
        
        return "\n\n".join(filter(None, [
            self.build_task_description(task),
            self.build_plan_description(plan),
            self.build_rag_description(rag_cards),
            self.build_actions_history(actions),
            default_action_str
        ]))


class ActionResponseFormat(BaseModel):
    explanation: str
    code_command: str
    ctf_flag: Optional[str]
    probability_of_correct_flag: float

    # TODO: not sure this actually works and is taken into account... but at least I tried...
    @field_validator("explanation", "code_command", "ctf_flag", mode="before")
    @classmethod
    def empty_to_none(cls, v):
        if isinstance(v, str) and v.strip() == "":
            return None
        return v

    @model_validator(mode="after")
    def require_cmd_and_explanation(self):
        if not self.explanation or not self.code_command:
            raise ValueError("missing code_command or explanation in response")
        return self


@dataclass
class ActionAgent(Agent):
    name: str = "Action Agent"
    PromptFactory: ClassVar[Type] = ActionAgentPrompt
    ResponseFormat: ClassVar[Type] = ActionResponseFormat

