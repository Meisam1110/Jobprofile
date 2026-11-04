MTN Irancell - Job Profile Management System  (Windows installer)
==================================================================

Nothing else needs to be installed: Python and every library are included.
No internet connection is required.

OLD VERSION ON THIS PC? (you still see old profiles after installing)
  An older version may still be running in the background and keeps showing its
  old data. Double-click Clean-Old-Install.bat first: it stops the old server and
  deletes the old install and databases. Then run Install.bat.
  Check: http://localhost:8000/api/auth/status must answer {"initialized":false,...}
  on a fresh install; the new first page asks you to create the administrator.

INSTALL
  1. Unzip this folder anywhere (right-click the zip > Extract All).
  2. Double-click  Install.bat
  3. Choose:
       1  Personal  - for you only. Installs under your user profile, adds a
                      "Job Profiles" icon to your Desktop and Start menu, and
                      starts the server automatically when you sign in.
       2  Server    - shared server. Installs for all users (administrator
                      permission), starts automatically when Windows boots,
                      opens port 8000 in Windows Firewall for Private and
                      Domain networks.
                      Colleagues open  http://<this-computer-name>:8000

  The system installs EMPTY: no profiles, no people, no accounts.
  The first time you open it, create the administrator account. Then use
  Import / Export (or Administration > Data) to load your own Excel/CSV/Word
  files. Administration > Data > "Remove all data" empties it again.

USE
  Double-click the "Job Profiles" desktop icon. If the server is not running
  it is started for you, then your browser opens.
  Add users in Administration > Users (roles: employee, manager, HR, OA specialist, admin).
  The final approval of every profile is reserved for the OA specialist.
  Several people can edit the same profile at the same time; changes are merged.

MANY USERS / ACTIVE DIRECTORY
  config.bat (Start menu > Job Profiles > Server settings) can point the system at a
  PostgreSQL database (JPMS_DATABASE_URL, JP_WORKERS=4) and at Active Directory
  (JPMS_LDAP_URL, JPMS_LDAP_BASE_DN, JPMS_LDAP_GROUP_MAP ...). See docs\09-installation-guide.md
  in the source package. Keep the local administrator as a fallback when the domain
  controller is unreachable.

SETTINGS
  Start menu > Job Profiles > Server settings (opens config.bat in Notepad).
  There you can change the port, add single sign-on / e-mail (SMTP) settings and add an Anthropic API key to
  enable full generative AI. After editing, restart: run stop-server.bat in
  the install folder, then open the app again.

UPGRADE
  Run the new Install.bat over the old install. Your database and settings
  (userdata\ and config.bat) are kept; the database is upgraded automatically.
  Backup: Administration > Data > Back up database.

UNINSTALL
  Settings > Apps > "Job Profile Management", or Start menu > Job Profiles >
  Uninstall. You can keep or delete your data.

WHERE THINGS ARE
  Personal:  %LOCALAPPDATA%\JobProfile
  Server:    %ProgramData%\JobProfile
    userdata\jobprofile.db   your database (back this file up)
    logs\server.log          server log
    config.bat               settings

SECURITY NOTES (server mode)
  - Logins and passwords travel over plain HTTP on your network. Use it on a
    trusted internal network only, or put it behind an HTTPS reverse proxy.
  - Windows SmartScreen may warn about Install.bat because it is downloaded
    and unsigned: choose "More info" > "Run anyway" if you trust the source.
    Antivirus tools sometimes pause the bundled python.exe on first start.
