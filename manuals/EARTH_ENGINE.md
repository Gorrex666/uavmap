# Earth Engine setup

The app uses Google Earth Engine to download building and ground heights for **new**
missions. Missions already analyzed work without it (also offline).

Inside the city building data Earth Engine is needed only **once**, to download the
city's ground heights (`city_ground_fabdem.npz`). After that, missions inside the city are
checked on your computer, also offline (`config.ini [earthengine] inside_city = local`). Earth
Engine is still used for the parts of a route or line of sight outside the city data (sent in
parts of 200 rays, shown as "waiting for Earth Engine (part 3 / 12)"), and for everything with
`inside_city = earthengine` (as before 0.5: Open Buildings is then also checked inside the city). Earth Engine needs a
**Google Cloud project of your own**: the app doesn't come with one, and you can't use
someone else's project unless its owner gives your Google account access.

Inside a **downloaded area** (Building data > This mission's area > Download) Earth Engine is
needed only for the download itself: checks there run on your computer, also offline.

**1. Register a Cloud project for Earth Engine**

1. Open <https://code.earthengine.google.com/register> and sign in with your Google account.
2. Choose the type of use that applies to you (non-commercial use is free), then create a
   new Cloud project or pick one you have. This also turns on the Earth Engine API for it.
3. Copy the **project ID**. It's in the project picker at the top of
   <https://console.cloud.google.com>, in the *ID* column (not the name). It looks like
   `ee-yourname` or `my-project-123456`.

**2. Put the project ID in `config.ini`**

The installer asks for it and saves it. To set or change it later, edit `config.ini`
in the app folder (`~/uavmap/config.ini`; Windows: Start menu > **uavmap data folder**) and save.
No restart needed: the next new mission uses it.

```ini
[earthengine]
project = my-project-123456
```

`config.ini` is never uploaded to GitHub (`.gitignore`), so your project ID stays on
your PC. Older installs kept it in `project_id.txt`: the app moves it to `config.ini` by itself.
(For special cases, `UAVMAP_PROJECT=...` or `app.py --project ...` win over `config.ini`.)

**3. Sign in and check**

The Linux installer (`packaging/linux/1install.sh`) signs you in (a browser opens) and checks everything. To do it by hand:

```sh
.venv/bin/earthengine authenticate     # once; saved in ~/.config/earthengine, not in the app folder
.venv/bin/python lib/ee_setup.py       # checks the project and every dataset the app uses
.venv/bin/python lib/ee_setup.py --at -32.95 -60.66   # ...also at your flying area (lat lon)
```

On Windows, use the Start menu item **uavmap - Earth Engine sign-in**: it signs you in,
asks for the project ID if it's missing and runs the same check.

`ee_setup.py` prints OK or FAILED for each dataset (Open Buildings 2.5D, Copernicus DEM,
FABDEM, Open Buildings v3 outlines) and for the query the app runs. Open Buildings only
covers parts of the world (Africa, Latin America, South and Southeast Asia); elsewhere, import local building data
(see [BUILDING_DATA.md](BUILDING_DATA.md)).

**If something goes wrong**

The app, the installer and `ee_setup.py` say what's wrong in plain words. The usual ones:

| Message | What to do |
|---|---|
| The project ID is still the example value | Put your own project ID in `config.ini` (step 2). |
| `... is not a valid Cloud project ID` | Use the project **ID**, not its display name (step 1.3). |
| Your Google account can't use project ... (`Caller does not have required permission to use project`) | Wrong project ID, or you signed in with another Google account. Check the ID, then sign in again with the right account: `.venv/bin/earthengine authenticate --force`. If someone else owns the project, they must give your account the **Service Usage Consumer** role (Cloud console > IAM & Admin > IAM). |
| ... is not registered for Earth Engine | Register the project (step 1). |
| The Earth Engine API is off | Cloud console > APIs & Services > Library > *Google Earth Engine API* > Enable. |
| Not signed in to Earth Engine | `.venv/bin/earthengine authenticate` |
| Earth Engine did not answer in 20 s | No internet, or a network problem. uavmap starts anyway: saved missions and downloaded areas work, the next new check tries again. Test the internet: `curl -4 -sI https://oauth2.googleapis.com/` (IPv4) and the same with `-6` (IPv6). Since 0.600 uavmap uses IPv4 first, so a broken IPv6 alone no longer stops it. |
