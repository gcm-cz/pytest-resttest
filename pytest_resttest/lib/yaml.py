from typing import Any

from ruamel import yaml as ruamel

from pytest_resttest.compare.partial import Unsorted, PartialList


class CustomRepresenter(ruamel.RoundTripRepresenter):
    def represent_undefined(self, data: Any) -> Any:
        if isinstance(data, int):
            return self.represent_int(str(data))

        if isinstance(data, float):
            return self.represent_float(str(data))

        return self.represent_str(str(data))

    def __init__(
        self,
        default_style: Any = None,
        default_flow_style: Any = None,
        dumper: Any = None,
    ) -> None:
        super().__init__(
            default_style=default_style,
            default_flow_style=default_flow_style,
            dumper=dumper,
        )
        self.add_representer(None, self.__class__.represent_undefined)


class YAML(ruamel.YAML):
    def __init__(self) -> None:
        super().__init__()
        self.Representer = CustomRepresenter
        self.register_class(Unsorted)
        self.register_class(PartialList)
