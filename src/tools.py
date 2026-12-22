from copy import deepcopy


_COLUMNS: tuple[dict[str, object], ...] = (
    {
        "name": "DPLURAL",
        "storage_type": "VARCHAR",
        "meaning": "Plurality recode",
        "valid_values": "1-4",
        "value_labels": {
            "1": "Single",
            "2": "Twin",
            "3": "Triplet",
            "4": "Quadruplet or higher",
        },
        "missing_values": "Blank means not reported where applicable.",
    },
    {
        "name": "MAGER",
        "storage_type": "TINYINT",
        "meaning": "Mother's age in single years",
        "valid_values": "12-50",
        "special_codes": {
            "12": "10-12 years",
            "50": "50 years or older",
        },
        "missing_values": "Blank means not reported where applicable.",
    },
    {
        "name": "DBWT",
        "storage_type": "SMALLINT",
        "meaning": "Birth weight in grams",
        "valid_values": "227-8165",
        "special_codes": {"9999": "Not stated"},
        "missing_values": "9999 means not stated; blank means not reported where applicable.",
    },
    {
        "name": "MRACEHISP",
        "storage_type": "VARCHAR",
        "meaning": "Mother's race and Hispanic origin recode",
        "valid_values": "1-7",
        "value_labels": {
            "1": "Non-Hispanic White only",
            "2": "Non-Hispanic Black only",
            "3": "Non-Hispanic AIAN only",
            "4": "Non-Hispanic Asian only",
            "5": "Non-Hispanic NHOPI only",
            "6": "Non-Hispanic more than one race",
            "7": "Hispanic",
        },
        "special_codes": {"8": "Origin unknown or not stated"},
        "missing_values": "8 means unknown/not stated; blank means not reported where applicable.",
    },
    {
        "name": "MEDUC",
        "storage_type": "VARCHAR",
        "meaning": "Mother's education",
        "valid_values": "1-8",
        "value_labels": {
            "1": "8th grade or less",
            "2": "9th through 12th grade, no diploma",
            "3": "High school graduate or GED",
            "4": "Some college, no degree",
            "5": "Associate degree",
            "6": "Bachelor's degree",
            "7": "Master's degree",
            "8": "Doctorate or professional degree",
        },
        "special_codes": {"9": "Unknown"},
        "missing_values": "9 means unknown; blank means not reported where applicable.",
    },
    {
        "name": "F_MEDUC",
        "storage_type": "VARCHAR",
        "meaning": "Reporting flag for mother's education",
        "value_labels": {"0": "Non-reporting", "1": "Reporting"},
        "missing_values": "Blank means not reported where applicable.",
    },
    {
        "name": "LBO_REC",
        "storage_type": "TINYINT",
        "meaning": "Live birth order recode",
        "valid_values": "1-8",
        "special_codes": {
            "8": "8 or more live births",
            "9": "Unknown or not stated",
        },
        "missing_values": "9 means unknown/not stated; blank means not reported where applicable.",
    },
    {
        "name": "SEX",
        "storage_type": "VARCHAR",
        "meaning": "Sex of infant",
        "value_labels": {"M": "Male", "F": "Female"},
        "missing_values": "Blank means not reported where applicable.",
    },
    {
        "name": "OEGest_Comb",
        "storage_type": "TINYINT",
        "meaning": "Obstetric estimate of gestation in weeks",
        "valid_values": "17-47",
        "special_codes": {"99": "Not stated"},
        "missing_values": "99 means not stated; blank means not reported where applicable.",
    },
)


def describe_columns() -> dict[str, object]:
    return {
        "source": (
            "2025 NCHS Natality Public Use File User Guide: "
            "https://ftp.cdc.gov/pub/Health_Statistics/NCHS/"
            "Dataset_Documentation/DVS/natality/UserGuide2025.pdf"
        ),
        "columns": deepcopy(_COLUMNS),
        "definitions": {
            "singleton": "DPLURAL = '1'",
            "low_birth_weight": "Valid DBWT < 2500 grams",
            "primary_prevalence_cohort": (
                "Singleton births with MAGER 12-50 and DBWT 227-8165."
            ),
            "prevalence_denominator": (
                "All births in the primary prevalence cohort; "
                "regression covariate completeness is not required."
            ),
        },
    }
