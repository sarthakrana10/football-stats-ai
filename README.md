# Soccer Stats AI

A chatbot that answers football stats questions in plain English and shows the data behind every number, so you can check it.

## Owner setup

The owner reviews logged questions at `<site>/admin`, signing in with an email link.

### Vercel environment variables

- `ADMIN_EMAIL`: the owner's email, the only one that can sign in.
- `SUPABASE_URL`: the Supabase project URL.
- `SUPABASE_ANON_KEY`: the Supabase anon (public) key.
- `SUPABASE_JWT_SECRET`: the Supabase JWT secret. The admin pages refuse everyone while it is blank.
- `SITE_URL`: the site's address, such as `https://example.com`. Sign-in links go to `SITE_URL/admin`.
- `AI_DATABASE_URL`: the database URL for the `stats_ai` role, which runs the SQL of Computed Answers and can read only the AI views.

### Supabase settings

- Authentication: the Email provider is on and new sign-ups are off.
- Add the owner as a user with the `ADMIN_EMAIL` address.
- Add `<site>/admin` to the allowed redirect URLs.
- Keep the legacy HS256 JWT secret: the app checks sign-in tokens with it.

### GitHub secrets for the weekly export

The question log is exported to a private repo by running the "Weekly export" workflow.

- `EXPORT_REPO`: the private repo, as `owner/name`. It needs at least one commit.
- `EXPORT_TOKEN`: a fine-grained token for that repo only, with Contents read and write.
