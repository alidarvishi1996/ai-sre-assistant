"""Gateway credential validation shared by both processes."""

from typing import Annotated

from pydantic import AfterValidator, SecretStr


def validate_key(key: SecretStr) -> SecretStr:
    value = key.get_secret_value()
    if (
        not 32 <= len(value) <= 512
        or not value.isascii()
        or not value.isprintable()
        or " " in value
    ):
        raise ValueError("Provide 32 to 512 visible ASCII characters without spaces")
    return key


GatewayKey = Annotated[SecretStr, AfterValidator(validate_key)]
