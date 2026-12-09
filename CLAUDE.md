# Local Password

## Deploy (website)

The website is `site/`, published to https://localpassword.org/ by cPanel Git Version
Control. `.cpanel.yml` copies `site/` into `/home/rjsamuel/public_html/` with rsync,
without `--delete`, and never touches the server's `.htaccess`, `php.ini`, `.user.ini`,
`cgi-bin` or `.well-known`. Do not add `--delete` without asking the maintainer.
Copies get 755/644, and `public_html` keeps the host's mode (750).

Staging is Netlify (`netlify.toml`): every pull request gets a preview address,
and `main` is at https://localpassword268.netlify.app/. Staging is never indexed.

1. Commit, open a pull request, and have the maintainer look at its Netlify preview.
   Merge to `main` on GitHub only when they say so.
2. From the maintainer's computer (SSH alias `localpassword`), with `main` up to date:
   `git push cpanel main`. A push to `main` deploys automatically.
3. If it did not deploy, run:
   `ssh localpassword "uapi VersionControlDeployment create repository_root=/home/rjsamuel/repositories/localpassword.org"`
4. Check: `ssh localpassword "ls -la ~/public_html"` and open https://localpassword.org/.
