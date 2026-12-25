# Earth Engine setup

uavmap gets building and ground heights for **new** missions from Google Earth Engine. You need
a Google Cloud project of your own. It is free for non-commercial use.

## When it is needed

| | Earth Engine |
|---|---|
| A saved mission | No |
| A new mission inside the city building data | Once, to download the city's ground heights |
| A new mission inside a downloaded area | Once, to download the area |
| A new mission anywhere else | Every time |

## 1. Make a project

1. Open <https://code.earthengine.google.com/register> and sign in with your Google account.
2. Choose your type of use, then make a new Cloud project or pick one you have.
3. Copy the **project ID**. It is at the top of <https://console.cloud.google.com>, in the project
   list, in the *ID* column (not the name). It looks like `ee-yourname` or `my-project-123456`.

## 2. Give uavmap the ID and sign in

**Linux:** the installer asks for both. Later, in the app folder:

```sh
.venv/bin/python lib/ee_setup.py --set my-project-123456
.venv/bin/earthengine authenticate
```

**Windows:** Start menu > **uavmap - Earth Engine sign-in**. It asks for the ID too.

You can also write the ID in `config.ini`, or in **All settings (config.ini)** in the left panel. No restart needed:

```ini
[earthengine]
project = my-project-123456
```

## 3. Check it

**Windows:** the sign-in checks it at the end. **Linux**, in the app folder:

```sh
.venv/bin/python lib/ee_setup.py                      # OK or FAILED for each dataset
.venv/bin/python lib/ee_setup.py --at -32.95 -60.66   # the same where you fly (lat lon)
```

Open Buildings covers Africa, Latin America, and South and Southeast Asia. Elsewhere, import building
data of your own: [BUILDING_DATA.md](BUILDING_DATA.md).

## If something goes wrong

| Message | What to do |
|---|---|
| The project ID is still the example value | Put your own ID in `config.ini` |
| `... is not a valid Cloud project ID` | Use the project **ID**, not its name |
| Your Google account can't use project ... | Wrong ID, or another Google account. Check the ID, then sign in with the right account: `.venv/bin/earthengine authenticate --force`. Somebody else's project: they must give your account the **Service Usage Consumer** role (Cloud console > IAM & Admin > IAM) |
| ... is not registered for Earth Engine | Register it (step 1) |
| The Earth Engine API is off | Cloud console > APIs & Services > Library > *Google Earth Engine API* > Enable |
| Not signed in to Earth Engine | Sign in (step 2) |
| Earth Engine did not answer in 20 s | No internet, or a network problem. Saved missions and downloaded areas still work. The next new check tries again |

The ID stays on your computer: `config.ini` is never uploaded to GitHub.
