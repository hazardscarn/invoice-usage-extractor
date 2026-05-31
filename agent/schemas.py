# agent/schemas.py
from pydantic import BaseModel

class DataPoint(BaseModel):
    period: str          # "YYYY-MM-DD" — exact date for daily charts, first day of month for monthly
    value: float | None = None
    validated: bool = False

class AdditionalSeries(BaseModel):
    label: str
    unit: str | None = None
    data: list[DataPoint] = []

class ChartData(BaseModel):
    chart_title: str
    unit: str
    usage: list[DataPoint]
    additional_series: list[AdditionalSeries]

class BillExtractionResult(BaseModel):
    account_number: str | None = None
    billing_date: str | None = None  # "YYYY-MM-DD" - anchor for year inference
    utility_types: list[str] = []    # ["electric", "gas"]
    charts: list[ChartData] = []
    validation_notes: list[str] = []
    validated: bool = False          # True only if ALL primary usage points validated
    raw_markdown: str = ""