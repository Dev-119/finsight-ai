from pydantic import BaseModel, SecretStr


class SessionCreate(BaseModel):
    api_key: SecretStr


class SessionRead(BaseModel):
    authenticated: bool
    auth_required: bool
