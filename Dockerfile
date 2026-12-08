FROM tobix/pywine:3.10

WORKDIR /src

COPY requirements.txt .
RUN xvfb-run sh -c "wine pip install --no-cache-dir --no-warn-script-location -r requirements.txt; wineserver -w"

COPY main.py yuuik_icon.ico ./
COPY src ./src

CMD ["wine", "pyinstaller", "--noconsole", "--onefile", "--clean", "--uac-admin", "--icon=yuuik_icon.ico", "--add-data", "yuuik_icon.ico;.", "--paths", "src", "--hidden-import=pydirectinput", "--hidden-import=keyboard", "--name", "RobRunHelper", "main.py"]
