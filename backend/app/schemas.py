from typing import Literal
from pydantic import BaseModel, Field, field_validator, model_validator

DataType = Literal["text","long_text","integer","decimal","date","boolean","email","phone","url","list","json"]

class FieldSpec(BaseModel):
    field_key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,99}$")
    field_label: str = Field(min_length=1, max_length=200)
    data_type: DataType = "text"
    extraction_instruction: str = Field(default="", max_length=2000)
    is_required: bool = False
    is_contact_or_private: bool = False
    profile_source_key: Literal["full_name","email","phone"] | None = None

class Criterion(BaseModel):
    criterion_key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,99}$")
    criterion_label: str = Field(min_length=1, max_length=200)
    requirement_text: str = Field(min_length=1, max_length=2000)
    requirement_type: Literal["experience","education","skill","certification","other"] = "other"
    is_essential: bool = False

class PositionSpec(BaseModel):
    position_name: str = Field(min_length=1,max_length=200)
    department: str = Field(default="",max_length=150)
    job_description: str = Field(default="",max_length=8000)
    fields: list[FieldSpec] = Field(min_length=1,max_length=50)
    criteria: list[Criterion] = Field(default_factory=list,max_length=30)

    @model_validator(mode="after")
    def check_keys(self):
        for items,attr in [(self.fields,"field_key"),(self.criteria,"criterion_key")]:
            keys=[getattr(x,attr) for x in items]
            if len(keys)!=len(set(keys)):
                raise ValueError("Field and criterion keys must be unique.")
        return self

class Login(BaseModel):
    email: str = Field(min_length=3,max_length=254)
    password: str = Field(min_length=1,max_length=512)

class Override(BaseModel):
    field_id: int = Field(gt=0)
    value: object = None
    active: bool = True

class Review(BaseModel):
    row_version: int = Field(gt=0)
    review_status: Literal["pending","confirmed","corrected","not_selected"]
    review_notes: str = Field(default="",max_length=5000)
    values: list[Override] = Field(default_factory=list,max_length=50)
