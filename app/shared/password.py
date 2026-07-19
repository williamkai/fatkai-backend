BCRYPT_MAX_PASSWORD_BYTES = 72


def validate_bcrypt_password_bytes(password: str) -> str:
    if len(password.encode("utf-8")) > BCRYPT_MAX_PASSWORD_BYTES:
        raise ValueError("密碼的UTF-8編碼不可超過72 bytes")
    return password
