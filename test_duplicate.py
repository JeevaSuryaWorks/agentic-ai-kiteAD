from src.rag.duplicate import check_duplicate

tests = [
    ("Login works even when password field is left blank", "login"),
    ("Order gets created twice when I double click the button", "checkout"),
    ("Profile picture upload fails for large files", None),
]

for desc, feature in tests:
    print(desc)
    print(check_duplicate(desc, feature))
    print()
