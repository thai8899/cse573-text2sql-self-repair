import logging

import torch
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
)


logger = logging.getLogger(__name__)


class PlannerHFRunner:
    """
    Lightweight instruction-following model runner for the
    logical-planning stage.

    Default:
        Qwen/Qwen2.5-1.5B-Instruct

    This runner is deliberately separate from SQLCoder.

    Responsibilities:

        PlannerHFRunner
            -> logical/TRC planning

        SQLCoder runner
            -> SQL synthesis and SQL repair

    Qwen is an instruction/chat model, so prompts are wrapped using
    the tokenizer's official chat template before generation.
    """

    def __init__(
        self,
        model_name: str = (
            "Qwen/Qwen2.5-1.5B-Instruct"
        ),
        device: str = "cuda",
    ):
        self.model_name = model_name
        self.device = device

        print(
            (
                f"Loading planner model "
                f"{model_name}..."
            ),
            flush=True,
        )

        self.tokenizer = (
            AutoTokenizer
            .from_pretrained(
                model_name
            )
        )

        # --------------------------------------------------------
        # Load the planner.
        #
        # device_map="auto" allows Accelerate to place the small
        # planner alongside SQLCoder if memory permits.
        # --------------------------------------------------------

        self.model = (
            AutoModelForCausalLM
            .from_pretrained(
                model_name,
                torch_dtype=torch.float16,
                device_map="auto",
            )
        )

        self.model.eval()

        print(
            "Planner model loaded successfully!",
            flush=True,
        )

    # ============================================================
    # Prompt formatting
    # ============================================================

    def _format_prompt(
        self,
        prompt: str,
    ) -> str:
        """
        Use Qwen's chat template.

        This is important. Unlike SQLCoder, Qwen2.5-Instruct expects
        instruction/chat formatting.
        """

        messages = [
            {
                "role": "system",
                "content": (
                    "You are the logical planning component "
                    "of a Text-to-SQL system. "
                    "Follow output-format instructions exactly. "
                    "Use only database schema identifiers "
                    "provided by the user."
                ),
            },
            {
                "role": "user",
                "content": prompt,
            },
        ]

        return (
            self.tokenizer
            .apply_chat_template(
                messages,
                tokenize=False,
                add_generation_prompt=True,
            )
        )

    # ============================================================
    # Generation
    # ============================================================

    @torch.inference_mode()
    def generate(
        self,
        prompt: str,
        **kwargs,
    ) -> str:

        formatted_prompt = (
            self._format_prompt(
                prompt
            )
        )

        inputs = (
            self.tokenizer(
                formatted_prompt,
                return_tensors="pt",
            )
        )

        # --------------------------------------------------------
        # Put inputs on the model's embedding device.
        #
        # With device_map="auto", model.device normally resolves to
        # the correct first device for this small model.
        # --------------------------------------------------------

        input_device = (
            self.model.device
        )

        inputs = {
            key: value.to(
                input_device
            )
            for (
                key,
                value,
            )
            in inputs.items()
        }

        input_length = (
            inputs[
                "input_ids"
            ]
            .shape[-1]
        )

        generation_params = {
            "max_new_tokens": 300,
            "do_sample": False,
            "num_beams": 1,
            "eos_token_id": (
                self.tokenizer
                .eos_token_id
            ),
            "pad_token_id": (
                self.tokenizer
                .eos_token_id
            ),
        }

        generation_params.update(
            kwargs
        )

        outputs = (
            self.model.generate(
                **inputs,
                **generation_params,
            )
        )

        new_tokens = (
            outputs[0][
                input_length:
            ]
        )

        result = (
            self.tokenizer
            .decode(
                new_tokens,
                skip_special_tokens=True,
            )
            .strip()
        )

        return result

    def __call__(
        self,
        prompt: str,
        **kwargs,
    ) -> str:

        return (
            self.generate(
                prompt,
                **kwargs,
            )
        )