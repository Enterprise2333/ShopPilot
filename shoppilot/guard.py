"""Enforce per-turn catalog policy before exposing product facts."""
import inspect
import json
from dataclasses import replace
from threading import Lock

from .catalog import TOOLS
from .shopping import Decision, ShoppingState, search_args

ALLOWED = {tool.__name__ for tool in TOOLS}
TARGET = {"detail": "get_product_detail", "search": "search_products", "compare": "compare_products",
          "compatibility": "check_compatibility", "details": "get_product_details"}


class ProductGuard:
    def __init__(self):
        self.lock = Lock()
        self.begin(Decision(ShoppingState()))

    def begin(self, plan):
        self.plan = plan
        self.seen = set()
        self.stopped = False
        self.result = None
        self.name = ""

    def execute(self, tool, args, kwargs):
        with self.lock:
            name = tool.__name__
            if name not in ALLOWED or self.stopped or len(self.seen) >= 5:
                return {"error": "STOP"}
            try:
                bound = inspect.signature(tool).bind(*args, **kwargs)
            except TypeError:
                return {"error": "BAD_ARGUMENTS"}
            bound.apply_defaults()
            params = dict(bound.arguments)
            required = TARGET.get(self.plan.action)
            if required and required != name:
                return {"error": "WRONG_TOOL", "required": required}
            if name == "search_products":
                # A planned search has already been authorized by the user.
                if required:
                    params = search_args(self.plan.state)
                elif self.plan.state.slots:
                    params.update(search_args(self.plan.state))
                if type(params.get("limit")) is int and params["limit"] > 3 and not required:
                    params["limit"] = 3
            elif self.plan.ids and required:
                if name == "get_product_detail":
                    params = {"product_id": self.plan.ids[0]}
                elif name == "check_compatibility":
                    if len(self.plan.ids) != 2:
                        return {"error": "INVALID_COUNT"}
                    params = dict(zip(("camera_id", "lens_id"), self.plan.ids))
                else:
                    params["product_ids"] = list(self.plan.ids)
            signature = (name, json.dumps(params, ensure_ascii=False, sort_keys=True).casefold())
            if signature in self.seen:
                return {"error": "DUPLICATE_CALL"}
            self.seen.add(signature)
            result = tool(**params)
            if "error" in result or result.get("total") == 0:
                self.stopped = True
            self.name, self.result = name, result
            return result

    def finish(self, previous):
        state = self.plan.state
        if self.name == "search_products" and "error" not in self.result:
            ids = tuple(p["product_id"] for p in self.result["items"])
            return replace(state, results=ids, version=max(previous.version + 1, state.version))
        if self.result and "error" in self.result:
            return previous
        return state
