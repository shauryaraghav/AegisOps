import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from config import Settings

logger = logging.getLogger("aegis.llm")


def _extract_json_block(raw_text: str) -> Dict[str, Any]:
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.DOTALL)
    if fence_match is not None:
        cleaned = fence_match.group(1).strip()
    else:
        start_idx = cleaned.find("{")
        end_idx = cleaned.rfind("}")
        if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
            cleaned = cleaned[start_idx : end_idx + 1]

    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("Expected JSON object from LLM response.")
    return parsed


def _build_chat_model(settings: Settings) -> Tuple[Optional[BaseChatModel], str]:
    provider = settings.llm_provider.lower()
    if provider == "heuristic":
        return None, "heuristic"

    if provider == "openai":
        if not settings.openai_api_key:
            return None, "heuristic"
        from langchain_openai import ChatOpenAI

        model = ChatOpenAI(
            model=settings.llm_model,
            temperature=settings.llm_temperature,
            api_key=settings.openai_api_key,
        )
        return model, f"openai:{settings.llm_model}"

    if provider == "anthropic":
        if not settings.anthropic_api_key:
            return None, "heuristic"
        from langchain_anthropic import ChatAnthropic

        model = ChatAnthropic(
            model=settings.llm_model,
            temperature=settings.llm_temperature,
            api_key=settings.anthropic_api_key,
        )
        return model, f"anthropic:{settings.llm_model}"

    if provider == "ollama":
        from langchain_ollama import ChatOllama

        model = ChatOllama(
            model=settings.llm_model,
            temperature=settings.llm_temperature,
            base_url=settings.ollama_base_url,
        )
        return model, f"ollama:{settings.llm_model}"

    logger.warning("Unknown LLM_PROVIDER '%s'; defaulting to heuristic.", provider)
    return None, "heuristic"


class AegisLLMClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._model, self._provider_label = _build_chat_model(settings)
        if self._model is None and settings.llm_provider != "heuristic":
            logger.info(
                "LLM provider '%s' not configured with credentials; using heuristic engine.",
                settings.llm_provider,
            )

    @property
    def provider_label(self) -> str:
        return self._provider_label

    async def diagnose_root_cause(
        self,
        error_logs: str,
        container_metadata: Dict[str, Any],
        relevant_files: Dict[str, str],
    ) -> Dict[str, Any]:
        if self._model is not None:
            try:
                return await self._llm_diagnose(
                    error_logs=error_logs,
                    container_metadata=container_metadata,
                    relevant_files=relevant_files,
                )
            except Exception as exc:
                logger.warning("LLM diagnosis failed (%s).", exc)
                if not self.settings.llm_fallback_to_heuristic:
                    raise

        return self._heuristic_diagnose(
            error_logs=error_logs,
            relevant_files=relevant_files,
        )

    async def generate_patches(
        self,
        error_logs: str,
        root_cause_analysis: Dict[str, Any],
        relevant_files: Dict[str, str],
        test_files: Dict[str, str],
        test_output: str,
        retry_count: int,
    ) -> Dict[str, str]:
        if self._model is not None:
            try:
                return await self._llm_generate_patches(
                    error_logs=error_logs,
                    root_cause_analysis=root_cause_analysis,
                    relevant_files=relevant_files,
                    test_files=test_files,
                    test_output=test_output,
                    retry_count=retry_count,
                )
            except Exception as exc:
                logger.warning("LLM patch generation failed (%s).", exc)
                if not self.settings.llm_fallback_to_heuristic:
                    raise

        return self._heuristic_generate_patches(
            error_logs=error_logs,
            root_cause_analysis=root_cause_analysis,
            relevant_files=relevant_files,
        )

    async def _llm_diagnose(
        self,
        error_logs: str,
        container_metadata: Dict[str, Any],
        relevant_files: Dict[str, str],
    ) -> Dict[str, Any]:
        assert self._model is not None
        files_block = self._format_files_for_prompt(relevant_files)
        system_prompt = (
            "You are AegisOps Debugger Agent, an expert SRE and Python software engineer. "
            "Analyze the container crash logs, metadata, and source files. "
            "Respond ONLY with valid JSON containing keys: "
            '"root_cause" (string), "affected_files" (list of relative file paths), '
            '"severity" ("critical"|"high"|"medium"|"low"), and "fix_strategy" (string).'
        )
        user_prompt = (
            f"## Error Logs\n```\n{error_logs}\n```\n\n"
            f"## Container Metadata\n```json\n{json.dumps(container_metadata, indent=2)}\n```\n\n"
            f"## Relevant Source Files\n{files_block}\n"
        )
        response = await self._model.ainvoke(
            [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
        )
        raw_content = str(response.content)
        parsed = _extract_json_block(raw_content)

        affected = parsed.get("affected_files", [])
        if not isinstance(affected, list):
            affected = list(relevant_files.keys())

        return {
            "root_cause": str(parsed.get("root_cause", "Unhandled runtime exception")),
            "affected_files": [str(item) for item in affected],
            "severity": str(parsed.get("severity", "high")).lower(),
            "fix_strategy": str(
                parsed.get("fix_strategy", "Add defensive validation and error handling.")
            ),
            "provider": self._provider_label,
        }

    async def _llm_generate_patches(
        self,
        error_logs: str,
        root_cause_analysis: Dict[str, Any],
        relevant_files: Dict[str, str],
        test_files: Dict[str, str],
        test_output: str,
        retry_count: int,
    ) -> Dict[str, str]:
        assert self._model is not None
        files_block = self._format_files_for_prompt(relevant_files)
        tests_block = self._format_files_for_prompt(test_files)
        retry_section = ""
        if retry_count > 0 and test_output:
            retry_section = (
                f"\n## Previous Sandbox Verification Failed (Attempt {retry_count})\n"
                f"Fix the remaining issues shown in pytest output:\n```\n{test_output}\n```\n"
            )

        system_prompt = (
            "You are AegisOps Patch Writer Agent. Generate minimal, clean, production-grade "
            "code modifications to resolve the diagnosed root cause without breaking existing "
            "public interfaces or tests. Avoid ternary operators in logic. "
            "Respond ONLY with valid JSON mapping relative file paths to the COMPLETE updated "
            'file content: {"files": {"path/to/file.py": "<full updated content>"}}.'
        )
        user_prompt = (
            f"## Root Cause Analysis\n```json\n{json.dumps(root_cause_analysis, indent=2)}\n```\n\n"
            f"## Crash Logs\n```\n{error_logs}\n```\n\n"
            f"## Source Files\n{files_block}\n\n"
            f"## Existing Tests\n{tests_block}\n"
            f"{retry_section}"
        )
        response = await self._model.ainvoke(
            [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
        )
        raw_content = str(response.content)
        parsed = _extract_json_block(raw_content)

        candidate_files = parsed.get("files", parsed)
        if not isinstance(candidate_files, dict):
            raise ValueError("LLM patch response did not include a 'files' dictionary.")

        updated: Dict[str, str] = {}
        for rel_path, content in candidate_files.items():
            if isinstance(content, str) and rel_path in relevant_files:
                updated[rel_path] = content

        if not updated:
            raise ValueError("LLM returned no valid updates for relevant source files.")
        return updated

    def _format_files_for_prompt(self, files: Dict[str, str]) -> str:
        if not files:
            return "(none)"
        sections: List[str] = []
        for path, content in files.items():
            sections.append(f"### {path}\n```python\n{content}\n```")
        return "\n\n".join(sections)

    def _heuristic_diagnose(
        self,
        error_logs: str,
        relevant_files: Dict[str, str],
    ) -> Dict[str, Any]:
        affected = list(relevant_files.keys())
        if "ZeroDivisionError" in error_logs:
            return {
                "root_cause": (
                    "Unhandled ZeroDivisionError triggered when dividing by a zero "
                    "denominator without prior input validation."
                ),
                "affected_files": affected,
                "severity": "high",
                "fix_strategy": (
                    "Validate that the denominator is non-zero before performing division "
                    "and return an explicit HTTP 400 error (or ValueError) when denominator == 0."
                ),
                "provider": "heuristic",
            }

        if "KeyError" in error_logs:
            return {
                "root_cause": (
                    "Unhandled KeyError from unchecked dictionary key access on external input."
                ),
                "affected_files": affected,
                "severity": "high",
                "fix_strategy": (
                    "Validate key membership prior to lookup and handle missing keys gracefully."
                ),
                "provider": "heuristic",
            }

        if "MemoryError" in error_logs or "OOM" in error_logs:
            return {
                "root_cause": "Container exceeded memory limits resulting in out-of-memory failure.",
                "affected_files": affected,
                "severity": "critical",
                "fix_strategy": "Bound allocation sizes and stream large payloads instead of buffering.",
                "provider": "heuristic",
            }

        return {
            "root_cause": (
                "Unhandled runtime exception detected in container logs without defensive error handling."
            ),
            "affected_files": affected,
            "severity": "high",
            "fix_strategy": (
                "Add explicit boundary checks and structured exception handling around the failing call."
            ),
            "provider": "heuristic",
        }

    def _heuristic_generate_patches(
        self,
        error_logs: str,
        root_cause_analysis: Dict[str, Any],
        relevant_files: Dict[str, str],
    ) -> Dict[str, str]:
        patched: Dict[str, str] = {}
        affected = root_cause_analysis.get("affected_files", [])
        target_paths: List[str] = []
        for item in affected:
            if item in relevant_files:
                target_paths.append(item)
        if not target_paths:
            target_paths = list(relevant_files.keys())

        for rel_path in target_paths:
            original = relevant_files[rel_path]
            updated = original

            if "ZeroDivisionError" in error_logs:
                updated = self._patch_zero_division(original)
            elif "KeyError" in error_logs:
                updated = self._patch_key_error(original)

            if updated != original:
                patched[rel_path] = updated

        return patched

    def _patch_zero_division(self, source: str) -> str:
        lines = source.splitlines()
        new_lines: List[str] = []
        uses_http_exception = "HTTPException" in source
        patched_once = False

        for line in lines:
            stripped = line.strip()
            if (
                not patched_once
                and "/" in stripped
                and not stripped.startswith("#")
                and ("denominator" in stripped or "divisor" in stripped)
            ):
                indent_len = len(line) - len(line.lstrip(" "))
                indent = " " * indent_len

                divisor_expr = "payload.denominator"
                if "payload.denominator" not in stripped:
                    if "denominator" in stripped:
                        divisor_expr = "denominator"
                    else:
                        divisor_expr = "divisor"

                new_lines.append(f"{indent}if {divisor_expr} == 0:")
                if uses_http_exception:
                    new_lines.append(
                        f'{indent}    raise HTTPException(status_code=400, detail="Denominator cannot be zero.")'
                    )
                else:
                    new_lines.append(
                        f'{indent}    raise ValueError("Denominator cannot be zero.")'
                    )
                patched_once = True
            new_lines.append(line)

        result = "\n".join(new_lines)
        if source.endswith("\n"):
            result = result + "\n"
        return result

    def _patch_key_error(self, source: str) -> str:
        match = re.search(r"(\w+)\[(\w+(?:\.\w+)*)\]", source)
        if match is None:
            return source
        mapping_name = match.group(1)
        key_expr = match.group(2)
        lines = source.splitlines()
        new_lines: List[str] = []
        uses_http_exception = "HTTPException" in source
        patched_once = False

        for line in lines:
            if not patched_once and f"{mapping_name}[{key_expr}]" in line:
                indent_len = len(line) - len(line.lstrip(" "))
                indent = " " * indent_len
                new_lines.append(f"{indent}if {key_expr} not in {mapping_name}:")
                if uses_http_exception:
                    new_lines.append(
                        f'{indent}    raise HTTPException(status_code=404, detail="Requested key was not found.")'
                    )
                else:
                    new_lines.append(
                        f'{indent}    raise ValueError("Requested key was not found.")'
                    )
                patched_once = True
            new_lines.append(line)

        result = "\n".join(new_lines)
        if source.endswith("\n"):
            result = result + "\n"
        return result
