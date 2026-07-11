"""
Workflow Validator

Validates manufacturing task graphs against JSON schemas,
graph integrity rules, and semantic constraints defined
inside Ontology.json.

Architecture preserved:

- WorkflowValidator
- ValidationIssue
- ValidationReport
- CLI:
      python validator.py workflow.json
"""

import argparse
import json
import logging
import sys

from pathlib import Path
from dataclasses import dataclass, asdict
from collections import defaultdict
from typing import Any, Dict, List, Optional, Set

try:
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource
except ImportError:
    raise ImportError(
        "Install dependencies:\n"
        "pip install jsonschema referencing"
    )


logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s: %(message)s"
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------

@dataclass
class ValidationIssue:
    code: str
    message: str
    task: Optional[str] = None


@dataclass
class ValidationReport:
    valid: bool
    errors: List[ValidationIssue]
    warnings: List[ValidationIssue]

    def to_dict(self):

        return {
            "valid": self.valid,
            "errors": [asdict(e) for e in self.errors],
            "warnings": [asdict(w) for w in self.warnings]
        }


# ---------------------------------------------------------
# Workflow Validator
# ---------------------------------------------------------

class WorkflowValidator:

    def __init__(
        self,
        ontology_path: str,
        task_schema_path: str,
        graph_schema_path: str
    ):

        self.ontology = self._load_json(ontology_path)
        self.task_schema = self._load_json(task_schema_path)
        self.graph_schema = self._load_json(graph_schema_path)

        self.errors: List[ValidationIssue] = []
        self.warnings: List[ValidationIssue] = []

        # -------------------------------------------------
        # Object Lookups
        # -------------------------------------------------

        self.object_instances = {
            x["id"]: x
            for x in self.ontology.get(
                "object_instances",
                []
            )
        }

        self.location_instances = {
            x["id"]: x
            for x in self.ontology.get(
                "location_instances",
                []
            )
        }

        self.resource_instances = {
            x["id"]: x
            for x in self.ontology.get(
                "resource_instances",
                []
            )
        }

        self.action_types = {
            x["id"]
            for x in self.ontology.get(
                "action_types",
                []
            )
        }

        # -------------------------------------------------
        # Ontology Rules
        # -------------------------------------------------

        self.action_resource_mapping = self.ontology.get(
            "action_resource_mapping",
            {}
        )

        self.capability_matrix = self.ontology.get(
            "resource_capability_matrix",
            {}
        )

        self.object_action_matrix = self.ontology.get(
            "object_action_matrix",
            {}
        )

        self.location_action_matrix = self.ontology.get(
            "location_action_matrix",
            {}
        )

        self.location_transitions = self.ontology.get(
            "allowed_location_transitions",
            {}
        )

        self.object_transformations = self.ontology.get(
            "object_transformations",
            []
        )

        self.inspection_rules = self.ontology.get(
            "inspection_rules",
            {}
        )

        self.assembly_rules = self.ontology.get(
            "assembly_rules",
            {}
        )

        # -------------------------------------------------
        # Transformation Lookup
        # -------------------------------------------------

        self.transform_lookup = {}

        for item in self.object_transformations:

            self.transform_lookup[item["action"]] = item

        # -------------------------------------------------
        # JSON Schema Registry
        # -------------------------------------------------

        registry = Registry()

        registry = registry.with_resource(
            "Task_Schema.json",
            Resource.from_contents(
                self.task_schema
            )
        )

        registry = registry.with_resource(
            "task_schema.json",
            Resource.from_contents(
                self.task_schema
            )
        )

        self.graph_validator = Draft202012Validator(
            self.graph_schema,
            registry=registry
        )

        self.task_validator = Draft202012Validator(
            self.task_schema
        )

    # ---------------------------------------------------------
    # Helper Methods
    # ---------------------------------------------------------

    @staticmethod
    def _load_json(filepath: str) -> Dict[str, Any]:

        path = Path(filepath)

        if not path.exists():
            raise FileNotFoundError(filepath)

        with open(path, "r") as f:
            return json.load(f)

    def _add_error(
        self,
        code: str,
        message: str,
        task: Optional[str] = None
    ):

        self.errors.append(
            ValidationIssue(
                code,
                message,
                task
            )
        )

    def _add_warning(
        self,
        code: str,
        message: str,
        task: Optional[str] = None
    ):

        self.warnings.append(
            ValidationIssue(
                code,
                message,
                task
            )
        )
            # ---------------------------------------------------------
    # Main Validation Entry
    # ---------------------------------------------------------

    def validate(
        self,
        workflow_data: Dict[str, Any]
    ) -> ValidationReport:
        """
        Entry point for complete workflow validation.
        """

        self.errors.clear()
        self.warnings.clear()

        # ---------------------------------------------
        # Step 1
        # JSON Schema Validation
        # ---------------------------------------------

        if not self._validate_json_schemas(workflow_data):

            return ValidationReport(
                valid=False,
                errors=self.errors,
                warnings=self.warnings
            )

        tasks = workflow_data.get("tasks", [])

        # ---------------------------------------------
        # Step 2
        # Graph Validation
        # ---------------------------------------------

        self._validate_graph_structure(tasks)

        # ---------------------------------------------
        # Step 3
        # Semantic Validation
        # ---------------------------------------------

        self._validate_semantics(tasks)

        return ValidationReport(
            valid=(len(self.errors) == 0),
            errors=self.errors,
            warnings=self.warnings
        )

    # ---------------------------------------------------------
    # JSON Schema Validation
    # ---------------------------------------------------------

    def _validate_json_schemas(
        self,
        workflow_data: Dict[str, Any]
    ) -> bool:

        structurally_valid = True

        # ---------------------------------------------
        # Validate Workflow
        # ---------------------------------------------

        workflow_errors = sorted(

            self.graph_validator.iter_errors(
                workflow_data
            ),

            key=lambda e: list(e.absolute_path)

        )

        for error in workflow_errors:

            location = ".".join(
                str(x)
                for x in error.absolute_path
            )

            if location:

                message = f"{location}: {error.message}"

            else:

                message = error.message

            self._add_error(

                "GRAPH_SCHEMA_ERROR",

                message

            )

            structurally_valid = False

        # ---------------------------------------------
        # Validate Individual Tasks
        # ---------------------------------------------

        tasks = workflow_data.get(
            "tasks",
            []
        )

        for index, task in enumerate(tasks):

            task_id = task.get(
                "task_id",
                f"TASK_{index}"
            )

            task_errors = sorted(

                self.task_validator.iter_errors(task),

                key=lambda e: list(e.absolute_path)

            )

            for error in task_errors:

                location = ".".join(
                    str(x)
                    for x in error.absolute_path
                )

                if location:

                    message = (
                        f"{location}: "
                        f"{error.message}"
                    )

                else:

                    message = error.message

                self._add_error(

                    "TASK_SCHEMA_ERROR",

                    message,

                    task_id

                )

                structurally_valid = False

        return structurally_valid
        # ---------------------------------------------------------
    # Graph Validation
    # ---------------------------------------------------------

    def _validate_graph_structure(
        self,
        tasks: List[Dict[str, Any]]
    ):

        task_ids: Set[str] = set()

        graph = defaultdict(list)

        predecessor_count = defaultdict(int)

        # -------------------------------------------------
        # Pass 1 : Collect Task IDs
        # -------------------------------------------------

        for task in tasks:

            task_id = task["task_id"]

            if task_id in task_ids:

                self._add_error(
                    "DUPLICATE_TASK_ID",
                    f"Task '{task_id}' appears more than once.",
                    task_id
                )

            task_ids.add(task_id)

        # -------------------------------------------------
        # Pass 2 : Validate predecessors
        # -------------------------------------------------

        for task in tasks:

            task_id = task["task_id"]

            predecessors = task.get(
                "predecessors",
                []
            )

            # Duplicate predecessors

            if len(predecessors) != len(set(predecessors)):

                self._add_error(
                    "DUPLICATE_PREDECESSOR",
                    "Duplicate predecessor detected.",
                    task_id
                )

            for predecessor in predecessors:

                # Self dependency

                if predecessor == task_id:

                    self._add_error(
                        "SELF_DEPENDENCY",
                        "Task depends on itself.",
                        task_id
                    )

                    continue

                # Missing predecessor

                if predecessor not in task_ids:

                    self._add_error(
                        "MISSING_PREDECESSOR",
                        f"Task '{predecessor}' does not exist.",
                        task_id
                    )

                    continue

                graph[predecessor].append(task_id)

                predecessor_count[task_id] += 1

        # -------------------------------------------------
        # Root node check
        # -------------------------------------------------

        roots = []

        for task in tasks:

            if predecessor_count[task["task_id"]] == 0:

                roots.append(task["task_id"])

        if len(roots) == 0:

            self._add_error(
                "NO_ROOT_NODE",
                "Workflow has no starting task."
            )

        elif len(roots) > 1:

            self._add_warning(
                "MULTIPLE_ROOTS",
                f"Workflow contains multiple roots: {roots}"
            )

        # -------------------------------------------------
        # Cycle Detection
        # -------------------------------------------------

        self._detect_cycles(
            task_ids,
            graph
        )
            # ---------------------------------------------------------
    # Cycle Detection
    # ---------------------------------------------------------

    def _detect_cycles(
        self,
        nodes: Set[str],
        graph: Dict[str, List[str]]
    ):

        visited = set()

        recursion_stack = set()

        def dfs(
            node: str,
            path: List[str]
        ):

            visited.add(node)

            recursion_stack.add(node)

            path.append(node)

            for neighbour in graph.get(node, []):

                if neighbour not in visited:

                    dfs(
                        neighbour,
                        path
                    )

                elif neighbour in recursion_stack:

                    cycle = (
                        path[path.index(neighbour):]
                        + [neighbour]
                    )

                    cycle_string = " -> ".join(cycle)

                    self._add_error(
                        "CYCLE_DETECTED",
                        f"Cyclic dependency detected: {cycle_string}"
                    )

            recursion_stack.remove(node)

            path.pop()

        for node in nodes:

            if node not in visited:

                dfs(
                    node,
                    []
                )
                    # ---------------------------------------------------------
    # Semantic Validation
    # ---------------------------------------------------------

    def _validate_semantics(
        self,
        tasks: List[Dict[str, Any]]
    ):

        # -------------------------------------------------
        # Track object type throughout workflow
        # -------------------------------------------------

        current_object_types = {}

        for obj_id, obj in self.object_instances.items():

            current_object_types[obj_id] = obj["type"]

        # -------------------------------------------------

        for task in tasks:

            task_id = task["task_id"]

            action = task.get("action")

            object_id = task.get("object")

            object_type = task.get("object_type")

            resource = task.get("resource")

            resource_type = task.get("resource_type")

            source = task.get("source")

            destination = task.get("destination")

            # ---------------------------------------------
            # Action existence
            # ---------------------------------------------

            if action not in self.action_types:

                self._add_error(
                    "INVALID_ACTION",
                    f"Unknown action '{action}'.",
                    task_id
                )

                continue

            # ---------------------------------------------
            # Object existence
            # ---------------------------------------------

            if object_id not in self.object_instances:

                self._add_error(
                    "INVALID_OBJECT",
                    f"Object '{object_id}' does not exist.",
                    task_id
                )

                continue

            actual_type = current_object_types.get(
                object_id
            )

            # ---------------------------------------------
            # Object Type Consistency
            # ---------------------------------------------

            if object_type != actual_type:

                self._add_error(

                    "OBJECT_TYPE_MISMATCH",

                    (
                        f"Object '{object_id}' "
                        f"is '{actual_type}' "
                        f"but task specifies "
                        f"'{object_type}'."
                    ),

                    task_id

                )

            # ---------------------------------------------
            # Resource existence
            # ---------------------------------------------

            if resource is not None:

                if resource not in self.resource_instances:

                    self._add_error(

                        "INVALID_RESOURCE",

                        f"Resource '{resource}' does not exist.",

                        task_id

                    )

                    continue

                ontology_resource = self.resource_instances[
                    resource
                ]

                actual_resource_type = ontology_resource["type"]

                # -----------------------------------------
                # Resource type consistency
                # -----------------------------------------

                if resource_type != actual_resource_type:

                    self._add_error(

                        "RESOURCE_TYPE_MISMATCH",

                        (
                            f"Resource '{resource}' "
                            f"is '{actual_resource_type}' "
                            f"but task specifies "
                            f"'{resource_type}'."
                        ),

                        task_id

                    )

                # -----------------------------------------
                # Capability Matrix
                # -----------------------------------------

                supported = self.capability_matrix.get(
                    actual_resource_type,
                    []
                )

                if action not in supported:

                    self._add_error(

                        "CAPABILITY_MISMATCH",

                        (
                            f"{actual_resource_type} "
                            f"cannot perform "
                            f"'{action}'."
                        ),

                        task_id

                    )

                # -----------------------------------------
                # Action Resource Mapping
                # -----------------------------------------

                allowed_resource_types = \
                    self.action_resource_mapping.get(
                        action,
                        []
                    )

                if actual_resource_type \
                        not in allowed_resource_types:

                    self._add_error(

                        "INVALID_RESOURCE_FOR_ACTION",

                        (
                            f"Action '{action}' "
                            f"requires "
                            f"{allowed_resource_types} "
                            f"but received "
                            f"{actual_resource_type}."
                        ),

                        task_id

                    )

            # ---------------------------------------------
            # Source Location
            # ---------------------------------------------

            if source is not None:

                if source not in self.location_instances:

                    self._add_error(

                        "INVALID_SOURCE",

                        f"Unknown location '{source}'.",

                        task_id

                    )

            # ---------------------------------------------
            # Destination Location
            # ---------------------------------------------

            if destination is not None:

                if destination not in self.location_instances:

                    self._add_error(

                        "INVALID_DESTINATION",

                        f"Unknown location '{destination}'.",

                        task_id

                    )
                                # ---------------------------------------------
            # Validate allowed location transition
            # ---------------------------------------------

            if source is not None and destination is not None:

                allowed_destinations = self.location_transitions.get(
                    source,
                    []
                )

                if destination not in allowed_destinations:

                    self._add_error(

                        "INVALID_TRANSITION",

                        (
                            f"Location transition "
                            f"'{source}' -> '{destination}' "
                            f"is not allowed."
                        ),

                        task_id

                    )

            # ---------------------------------------------
            # Object Action Matrix
            # ---------------------------------------------

            allowed_actions = self.object_action_matrix.get(
                actual_type,
                []
            )

            if action not in allowed_actions:

                self._add_error(

                    "INVALID_ACTION_FOR_OBJECT",

                    (
                        f"Object type '{actual_type}' "
                        f"cannot perform action '{action}'."
                    ),

                    task_id

                )

            # ---------------------------------------------
            # Update object location
            # ---------------------------------------------

            if destination is not None:

                self.object_instances[object_id][
                    "current_location"
                ] = destination

            # ---------------------------------------------
            # Object Transformations
            # ---------------------------------------------

            transformation = self.transform_lookup.get(action)

            if transformation is not None:

                # -----------------------------------------
                # Process Transformation
                # -----------------------------------------

                if action == "process":

                    expected_input = transformation["input"]

                    expected_output = transformation["output"]

                    if actual_type != expected_input:

                        self._add_error(

                            "INVALID_TRANSFORMATION",

                            (
                                f"Process expects "
                                f"'{expected_input}' "
                                f"but object is "
                                f"'{actual_type}'."
                            ),

                            task_id

                        )

                    else:

                        current_object_types[
                            object_id
                        ] = expected_output

                # -----------------------------------------
                # Inspection Transformation
                # -----------------------------------------

                elif action == "inspect":

                    if actual_type != transformation["input"]:

                        self._add_error(

                            "INVALID_INSPECTION_INPUT",

                            (
                                f"Inspection expects "
                                f"{transformation['input']} "
                                f"but received "
                                f"{actual_type}."
                            ),

                            task_id

                        )

                        continue

                    condition = task.get("condition")

                    if condition is None:

                        self._add_error(

                            "MISSING_INSPECTION_RESULT",

                            "Inspection requires PASS, FAIL or REWORK.",

                            task_id

                        )

                        continue

                    result = condition.get("value")
                    valid_results = self.inspection_rules.get(
    "valid_results",
    []
)

                    if result not in valid_results:

                        self._add_error(

                            "INVALID_INSPECTION_RESULT",

                            (
                                f"Inspection result '{result}' "
                                f"is invalid."
                            ),

                            task_id

                        )

                        continue

                    if result == "PASS":

                        current_object_types[
                            object_id
                        ] = transformation["pass_output"]

                        self.object_instances[
                            object_id
                        ]["current_location"] = \
                            self.inspection_rules[
                                "pass_destination"
                            ]

                    elif result == "FAIL":

                        current_object_types[
                            object_id
                        ] = transformation["fail_output"]

                        self.object_instances[
                            object_id
                        ]["current_location"] = \
                            self.inspection_rules[
                                "fail_destination"
                            ]

                    elif result == "REWORK":

                        current_object_types[
                            object_id
                        ] = transformation["rework_output"]

                        self.object_instances[
                            object_id
                        ]["current_location"] = \
                            self.inspection_rules[
                                "rework_destination"
                            ]

                # -----------------------------------------
                # Assembly Transformation
                # -----------------------------------------

                elif action == "assemble":

                    required_location = \
                        self.assembly_rules.get(
                            "required_location"
                        )

                    if source != required_location and \
                       destination != required_location:

                        self._add_error(

                            "INVALID_ASSEMBLY_LOCATION",

                            (
                                f"Assembly must occur at "
                                f"{required_location}."
                            ),

                            task_id

                        )

                    required_resource = \
                        self.assembly_rules.get(
                            "required_resource"
                        )

                    if resource_type != required_resource:

                        self._add_error(

                            "INVALID_ASSEMBLY_RESOURCE",

                            (
                                f"Assembly requires "
                                f"{required_resource}."
                            ),

                            task_id

                        )

                    current_object_types[
                        object_id
                    ] = transformation["output"]

            # ---------------------------------------------
            # Update object state
            # ---------------------------------------------

            result = task.get("result")

            if result is not None:

                state = result.get("object_state")

                if state is not None:

                    self.object_instances[
                        object_id
                    ]["state"] = state
                        # ---------------------------------------------------------
    # Utility Methods
    # ---------------------------------------------------------

    @staticmethod
    def load_workflow(filepath: str) -> Dict[str, Any]:
        """
        Load a workflow JSON file.
        """

        path = Path(filepath)

        if not path.exists():
            raise FileNotFoundError(
                f"Workflow file '{filepath}' not found."
            )

        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)


# ---------------------------------------------------------
# CLI
# ---------------------------------------------------------

def main():

    parser = argparse.ArgumentParser(
        description="Manufacturing Workflow Validator"
    )

    parser.add_argument(
        "workflow",
        help="Workflow JSON file"
    )

    parser.add_argument(
        "--ontology",
        default="Ontology.json",
        help="Ontology JSON"
    )

    parser.add_argument(
        "--task-schema",
        default="Task_Schema.json",
        help="Task Schema JSON"
    )

    parser.add_argument(
        "--graph-schema",
        default="TaskGraphSchema.json",
        help="Task Graph Schema JSON"
    )

    args = parser.parse_args()

    try:

        validator = WorkflowValidator(
            ontology_path=args.ontology,
            task_schema_path=args.task_schema,
            graph_schema_path=args.graph_schema
        )

        workflow = validator.load_workflow(
            args.workflow
        )

        report = validator.validate(
            workflow
        )

        print(
            json.dumps(
                report.to_dict(),
                indent=2
            )
        )

        if report.valid:
            sys.exit(0)

        sys.exit(1)

    except FileNotFoundError as exc:

        logger.error(str(exc))
        sys.exit(2)

    except json.JSONDecodeError as exc:

        logger.error(
            f"Invalid JSON: {exc}"
        )
        sys.exit(3)

    except Exception as exc:

        logger.exception(exc)
        sys.exit(99)


if __name__ == "__main__":
    main()
    