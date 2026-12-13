from pydantic import BaseModel, EmailStr, field_validator


class SignupRequest(BaseModel):
    email: EmailStr
    password: str
    name: str | None = None

    @field_validator("password")
    @classmethod
    def password_min_length(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters")
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserResponse(BaseModel):
    id: int
    email: str | None
    name: str | None = None
    organization_id: int | None = None
    provider_id: str | None = None


class AuthResponse(BaseModel):
    token: str
    user: UserResponse


class FirebaseSessionRequest(BaseModel):
    id_token: str
    portal: str = "customer"
    invite_token: str | None = None


class FirebaseSessionResponse(BaseModel):
    token: str
    user: UserResponse | None = None
    email: str | None = None
    role: str | None = None
    permissions: list[str] | None = None
    is_super_admin: bool = False
