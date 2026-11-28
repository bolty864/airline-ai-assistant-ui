from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Detection:
    data_type: str
    classification: str
    match_count: int
    confidence: float
    sampled_values: int
    risk_score: int
    risk: str


_PATTERNS = {
    "Passport": re.compile(r"(?<![A-Z0-9])[A-Z]{1,2}[0-9]{6,9}(?![A-Z0-9])", re.I),
    "Aadhaar Number": re.compile(r"(?<!\d)(?:\d{4}[ -]?){2}\d{4}(?!\d)"),
    "PAN Number": re.compile(r"(?<![A-Z0-9])[A-Z]{5}\d{4}[A-Z](?![A-Z0-9])", re.I),
    "Email Address": re.compile(r"(?i)(?<![\w.+-])[\w.+-]{1,64}@[\w.-]+\.[A-Z]{2,}(?!\w)"),
    "Phone Number": re.compile(r"(?<!\w)(?:\+?\d[\d ().-]{7,}\d)(?!\w)"),
    "PNR": re.compile(r"(?<![A-Z0-9])[A-Z0-9]{6}(?![A-Z0-9])", re.I),
    "Visa Number": re.compile(r"(?<![A-Z0-9])[A-Z0-9]{6,12}(?![A-Z0-9])", re.I),
    "Frequent Flyer Number": re.compile(r"(?<![A-Z0-9])[A-Z0-9]{8,20}(?![A-Z0-9])", re.I),
}
_LABELLED_PATTERNS = {
    "Phone Number": re.compile(r"(?i)(?:phone|mobile|telephone|tel)\s*(?:number|no\.?)?\s*[:#-]\s*(\+?\d[\d ().-]{7,}\d)"),
    "PNR": re.compile(r"(?i)(?:PNR|booking reference|record locator)\s*(?:number|no\.?)?\s*[:#-]\s*([A-Z0-9]{6,8})"),
    "Visa Number": re.compile(r"(?i)visa\s*(?:number|no\.?)?\s*[:#-]\s*([A-Z0-9]{6,12})"),
    "Frequent Flyer Number": re.compile(
        r"(?i)(?:frequent flyer|loyalty)\s*(?:number|no\.?)?\s*[:#-]\s*([A-Z0-9]{8,20})"
    ),
}

_FIELD_HINTS = {
    "Passenger Name": ({"passenger_name", "passengername", "pax_name", "customer_name", "traveller_name",
                        "traveler_name", "full_name", "first_name", "last_name", "given_name", "surname"},
                       "Personal Data", 0.88),
    "Passport": ({"passport", "passport_number", "passportnumber", "passport_no", "passportno"},
                 "Sensitive Personal Data", 0.98),
    "Aadhaar Number": ({"aadhaar", "aadhar", "aadhaar_number", "aadhaarnumber", "aadhar_number",
                        "aadharnumber"}, "Sensitive Personal Data", 0.99),
    "PAN Number": ({"pan", "pan_number", "pannumber", "pan_no", "panno"}, "Sensitive Personal Data", 0.98),
    "Email Address": ({"email", "email_address", "emailaddress", "e_mail"}, "Personal Data", 0.98),
    "Phone Number": ({"phone", "phone_number", "phonenumber", "mobile", "mobile_number", "mobilenumber",
                      "telephone", "contact_number"}, "Personal Data", 0.95),
    "Visa Number": ({"visa", "visa_number", "visanumber", "visa_no", "visano"},
                    "Sensitive Personal Data", 0.92),
    "PNR": ({"pnr", "pnr_number", "pnrnumber", "booking_reference", "bookingreference", "record_locator"},
            "Regulatory Data", 0.95),
    "Frequent Flyer Number": ({"frequent_flyer", "frequent_flyer_number", "frequentflyernumber",
                               "loyalty_number", "loyaltynumber", "ffn", "ff_number"},
                              "Regulatory Data", 0.92),
}


def detect(column: str, values: list[Any]) -> list[Detection]:
    normalized = re.sub(r"[^a-z0-9]+", "_", column.casefold()).strip("_")
    populated = [str(value)[:10000] for value in values if value is not None and str(value).strip()]
    detections: list[Detection] = []
    for data_type, pattern in _PATTERNS.items():
        hint = _FIELD_HINTS[data_type]
        hinted = normalized in hint[0]
        if data_type in _LABELLED_PATTERNS and not hinted:
            count = sum(bool(_LABELLED_PATTERNS[data_type].search(value)) for value in populated)
        else:
            count = sum(bool(pattern.search(value)) for value in populated)
        if hinted:
            count = max(count, len(populated))
        if not count:
            continue
        classification = hint[1]
        confidence = hint[2] if hinted else 0.82
        risk_score, risk = calculate_risk(classification, count)
        detections.append(Detection(data_type, classification, count, confidence, len(values), risk_score, risk))

    name_hint = _FIELD_HINTS["Passenger Name"][0]
    if normalized in name_hint and populated and not any(item.data_type == "Passenger Name" for item in detections):
        score, risk = calculate_risk("Personal Data", len(populated))
        detections.append(
            Detection("Passenger Name", "Personal Data", len(populated), 0.88, len(values), score, risk)
        )
    return detections


def calculate_risk(classification: str, count: int) -> tuple[int, str]:
    base = {
        "Personal Data": 25,
        "Sensitive Personal Data": 75,
        "Regulatory Data": 35,
    }[classification]
    score = min(
        100,
        base + (5 if count >= 10 else 0) + (20 if count >= 100 else 0) + (25 if count >= 1000 else 0),
    )
    level = "CRITICAL" if score >= 90 else "HIGH" if score >= 70 else "MEDIUM" if score >= 40 else "LOW"
    return score, level
