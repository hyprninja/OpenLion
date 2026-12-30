# Shared by the hooks here and by CI. Keeps the names on this computer (the account's full name,
# the home folder, the computer's name) and real email addresses out of commits and tags.
#
# The names are looked up when a check runs, so this file doesn't hold them, and a message only
# says what kind of thing was found.

# Addresses that identify nobody: GitHub's no-reply ones, and GitHub itself for merges made there.
safe_email='(@users\.noreply\.github\.com|^noreply@github\.com)$'

# One "kind<tab>text" line for each name on this computer worth looking for.
local_names() {
    printf 'your home folder\t%s\n' "/Users/$(whoami)/" "\\Users\\$(whoami)\\" "/home/$(whoami)/"
    if command -v scutil >/dev/null 2>&1; then
        printf "this account's full name\t%s\n" "$(id -F)"
        printf "this computer's name\t%s\n" "$(scutil --get ComputerName 2>/dev/null)" "$(scutil --get LocalHostName 2>/dev/null)"
    fi
}

# Reads text; fails when one of this computer's names is in it. $1 says what the text is.
check_text() {
    text=$(cat)
    found=0
    while IFS="$(printf '\t')" read -r kind name; do
        [ "${#name}" -ge 4 ] || continue
        if printf '%s' "$text" | grep -qiF -- "$name"; then
            echo "Stopped: $1 contains $kind." >&2
            found=1
        fi
    done <<EOF
$(local_names)
EOF
    return "$found"
}

# Reads "what<tab>email" lines; fails on any address that isn't a no-reply one.
check_emails() {
    found=0
    while IFS="$(printf '\t')" read -r what email; do
        [ -n "$what" ] || continue
        if ! printf '%s' "$email" | grep -qE "$safe_email"; then
            echo "Stopped: $what doesn't use a GitHub no-reply address." >&2
            found=1
        fi
    done
    [ "$found" -eq 0 ] || echo 'Set one for this repository: git config --local user.email <id>+<handle>@users.noreply.github.com' >&2
    return "$found"
}

# "what<tab>email" for the author and committer of each commit that git log's arguments select.
commit_emails() {
    git log --format='author of %h%x09%ae%ncommitter of %h%x09%ce' "$@"
}
