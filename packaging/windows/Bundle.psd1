# What the Windows installer brings along, with the checksum each download must have.
# Checked on 2026-12-26 against python.org's release page for 3.14.11.
@{
    # The name Windows shows, the folder it goes to, and the name of the icons.
    Name    = 'Local Call Assistant'
    # Windows and winget recognize the program by this. It never changes.
    AppId   = '6A591081-EB5E-4ACE-BDFA-9BA4D87F3440'
    # While this exists, the program does not start: the installer holds it while it
    # installs, updates or removes. desktop/starter.py has the same name (a test checks).
    MaintenanceMutex = 'LocalCallAssistant.Maintenance.6A591081-EB5E-4ACE-BDFA-9BA4D87F3440'
    Python  = @{
        # python.org's "embeddable package", made for being part of another program.
        # The same 3.14 the hashed package lists in launcher/windows were made for.
        Version = '3.14.11'
        Url     = 'https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip'
        Sha256  = '52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964'
        # The file that tells this Python where to look; its name carries the version.
        PathFile = 'python314._pth'
    }
    # uv itself is taken as launcher/windows/Parts.psd1 pins it, so there is one pin.
}
