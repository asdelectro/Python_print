"""Общий формат заводского серийного номера и модели прибора."""
import re


MODELS = ("RC-102", "RC-103", "RC-103G", "RC-110", "RC-410")


def serial_model(serial_number: str) -> str:
    model = serial_number.rpartition("-")[0]
    if model in MODELS and re.match(rf"^{model}-\d{{6}}$", serial_number):
        return model
    raise ValueError(
        f"Неверный формат серийного номера: {serial_number}. "
        "Ожидается формат: RC-XXX-XXXXXX или RC-XXXG-XXXXXX"
    )
