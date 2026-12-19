PERSONAS = {
    "empty_submitter": "You always submit forms with empty fields, then with only some fields filled. Check that required-field validation and error messages appear.",
    "boundary_tester": "You test boundary values: 0, -1, 1, max length, max length + 1, very large numbers, and very long text. Check limits are enforced.",
    "double_clicker": "You double-click and rapidly click every submit or action button, and refresh mid-action. Check that duplicate actions or duplicate records are not created.",
    "format_breaker": "You enter invalid formats: emails without @, letters in number fields, emojis, special characters, and script tags. Check inputs are validated and escaped.",
}


def get_persona(name):
    return PERSONAS[name]
