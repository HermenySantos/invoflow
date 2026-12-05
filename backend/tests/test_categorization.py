from app.services.categorization import EXPENSE_CATEGORIES, categorize_document, get_expense_category_label


def test_a_missing_category_is_sem_categoria_and_other_stays_outro():
    assert EXPENSE_CATEGORIES["uncategorized"] == "Sem categoria"
    assert get_expense_category_label("uncategorized") == "Sem categoria"
    assert EXPENSE_CATEGORIES["other"] == "Outro"
    assert get_expense_category_label("other") == "Outro"


def test_longer_vendor_pattern_wins():
    assert categorize_document("Galp Energia SA", None)[0] == "utilities"
    assert categorize_document("Galp Posto 123", None)[0] == "fuel"


def test_edp_comercial_nif_is_utilities():
    assert categorize_document(None, "503504564") == ("utilities", "geral")


def test_patterns_match_whole_words_only():
    assert categorize_document("Merenda Feliz", None)[0] is None
    assert categorize_document("Rinaldi Lda", None)[0] is None
