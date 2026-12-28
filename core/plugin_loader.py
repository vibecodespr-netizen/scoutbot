"""Automatic plugin discovery for collectors using pkgutil and importlib."""

from __future__ import annotations

import importlib
import logging
import pkgutil
from dataclasses import dataclass, field
from typing import Optional

import collectors  # package

from core.base_collector import BaseCollector

logger = logging.getLogger(__name__)


@dataclass
class Registration:
    name: str
    collector: Optional[BaseCollector] = None
    status: str = "registered"  # registered | disabled | failed
    error: Optional[str] = None
    module_name: Optional[str] = None


@dataclass
class DiscoveryResult:
    registered: list[BaseCollector] = field(default_factory=list)
    disabled: list[Registration] = field(default_factory=list)
    failed: list[Registration] = field(default_factory=list)

    @property
    def enabled(self) -> list[BaseCollector]:
        return self.registered


class PluginLoader:
    """Scans the collectors package and registers every concrete BaseCollector."""

    def __init__(self, package: object = None) -> None:
        self._package = package or collectors
        self._registrations: dict[str, Registration] = {}

    def discover(self) -> DiscoveryResult:
        result = DiscoveryResult()
        for module_info in sorted(pkgutil.iter_modules(self._package.__path__), key=lambda m: m.name):
            if module_info.name.startswith("_"):
                continue
            module_name = f"{self._package.__name__}.{module_info.name}"
            try:
                module = importlib.import_module(module_name)
            except Exception as exc:  # isolate broken plugins
                registration = Registration(
                    name=module_info.name, status="failed",
                    error=f"import failed: {exc}", module_name=module_name,
                )
                self._registrations[module_info.name] = registration
                result.failed.append(registration)
                logger.error("Collector module %s failed to import: %s", module_name, exc)
                continue

            found_any = False
            for attr_name in sorted(dir(module)):
                if attr_name.startswith("_"):
                    continue
                attr = getattr(module, attr_name)
                if not self._is_concrete_collector(attr):
                    continue
                try:
                    instance = attr()
                    registration = self._register(instance, module_info.name)
                except Exception as exc:
                    registration = Registration(
                        name=f"{module_info.name}.{attr_name}", status="failed",
                        error=f"instantiation failed: {exc}", module_name=module_name,
                    )
                    self._registrations[registration.name] = registration
                    result.failed.append(registration)
                    logger.error("Collector %s could not be instantiated: %s", registration.name, exc)
                    continue

                if registration.status == "registered":
                    result.registered.append(registration.collector)
                elif registration.status == "disabled":
                    result.disabled.append(registration)
                else:
                    result.failed.append(registration)
                found_any = True

            if not found_any:
                registration = Registration(
                    name=module_info.name, status="failed",
                    error="no BaseCollector subclass found", module_name=module_name,
                )
                self._registrations[registration.name] = registration
                result.failed.append(registration)
                logger.warning("Module %s exports no BaseCollector subclass", module_name)

        logger.info(
            "Plugin discovery: %d registered, %d disabled, %d failed",
            len(result.registered), len(result.disabled), len(result.failed),
        )
        return result

    def _is_concrete_collector(self, attr: object) -> bool:
        return (
            isinstance(attr, type)
            and issubclass(attr, BaseCollector)
            and attr is not BaseCollector
        )

    def _register(self, instance: BaseCollector, module_name: str) -> Registration:
        if instance.name in self._registrations:
            raise ValueError(f"duplicate collector name: {instance.name}")
        status = "registered" if instance.enabled else "disabled"
        registration = Registration(
            name=instance.name,
            collector=instance if status == "registered" else None,
            status=status,
            module_name=module_name,
        )
        self._registrations[instance.name] = registration
        if status == "registered":
            logger.info("Registered collector %s (%s, %s)", instance.name, instance.category, instance.frequency)
        else:
            logger.info("Collector %s discovered but disabled", instance.name)
        return registration

    def get(self, name: str) -> Optional[BaseCollector]:
        registration = self._registrations.get(name)
        return registration.collector if registration else None

    def all_registrations(self) -> list[Registration]:
        return list(self._registrations.values())
