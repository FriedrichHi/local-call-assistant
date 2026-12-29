# What the launcher of Call Assistant downloads, with sizes, sources and licences.
# The window of the first start shows these lines before it asks. Sizes are megabytes
# to download, checked on 2026-12-26 for 64-bit Windows and Python 3.14.
@{
    Name          = 'Call Assistant'
    Home          = 'https://github.com/FriedrichHi/local-call-assistant'
    PythonVersion = '3.14'
    # The folder in %LOCALAPPDATA% where the program keeps recordings and settings
    # (APP_DIR_NAME in config.py; tests/test_desktop.py checks that they agree).
    RuntimeFolder = 'local-call-assistant'

    Uv = @{
        # Used only when no uv of at least MinimumVersion is on this computer. An older
        # one may not know where to get Python 3.14 from; 0.12 is the oldest that was tried.
        MinimumVersion = '0.12.0'
        Version        = '0.14.0'
        Url            = 'https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-pc-windows-msvc.zip'
        Sha256         = '4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f'
        Megabytes      = 16
        From           = 'github.com/astral-sh/uv'
        Licence        = 'MIT or Apache-2.0'
    }

    Python = @{
        Megabytes = 25
        From      = 'github.com/astral-sh/python-build-standalone'
        Licence   = 'Python licence (PSF)'
    }

    # launcher/windows/requirements.txt, every file pinned with its checksum.
    Packages = @{
        Megabytes     = 92
        DiskMegabytes = 330
        From          = 'pypi.org'
        Licence       = 'MIT, BSD, Apache-2.0; FFmpeg: LGPL/GPL'
    }

    # launcher/windows/requirements-gpu.txt, only with an NVIDIA graphics card.
    Gpu = @{
        Megabytes     = 629
        DiskMegabytes = 1100
        From          = 'pypi.org'
        Licence       = 'NVIDIA, not open source'
    }

    ModelFrom    = 'huggingface.co/Systran'
    ModelLicence = 'MIT'
    Models = @(
        @{ Name = 'tiny';     Megabytes = 75;   About = 'smallest, many mistakes' }
        @{ Name = 'base';     Megabytes = 141;  About = 'fast, rough' }
        @{ Name = 'small';    Megabytes = 464;  About = 'good without a graphics card' }
        @{ Name = 'medium';   Megabytes = 1460; About = 'better, wants a graphics card' }
        @{ Name = 'large-v3'; Megabytes = 2948; About = 'most accurate, needs a graphics card to be quick' }
    )
}
