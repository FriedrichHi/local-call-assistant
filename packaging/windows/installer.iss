; The Windows installer of Local Call Assistant, for Inno Setup 6.7.
;
; Built by Build-Installer.ps1, which gathers the files and passes AppName, AppId,
; Publisher, MaintenanceMutex, PlainVersion, WindowsVersion, PythonVersion, Stage,
; Megabytes, PartsMegabytes, GpuMegabytes, SmallestModel and LargestModel (in words).
; For the installers that Test-Installer.ps1 uses to see an update fail, also Variant
; with FailsHalfway, with another Manifest, with LosesTheName or with LosesTheNameAtTheEnd.
; Those are never given out.
;
; It only puts the program there, for the current user and without administrator rights.
; The guided setup is the program's own first start, because an installer that comes
; through winget runs without showing anything. The speech parts are not in here: the
; first start downloads them after a yes.
;
; Its pages and words follow the installer of Voice Broker (packaging/windows there),
; so that both programs are installed the same way.

#ifndef Manifest
  #define Manifest "files.txt"
#endif

[Setup]
; Windows and winget know the program by this. It never changes.
AppId={{{#AppId}}
AppName={#AppName}
AppVersion={#WindowsVersion}
AppVerName={#AppName} {#PlainVersion}
VersionInfoVersion={#WindowsVersion}
UninstallDisplayName={#AppName}
UninstallDisplayIcon={app}\program\call-assistant.ico
AppPublisher={#Publisher}
AppPublisherURL=https://github.com/FriedrichHi/local-call-assistant
AppSupportURL=https://github.com/FriedrichHi/local-call-assistant/issues
AppUpdatesURL=https://github.com/FriedrichHi/local-call-assistant/releases

; For this user only, never with administrator rights.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\{#AppName}
MinVersion=10.0
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

DisableWelcomePage=no
DisableDirPage=yes
DisableProgramGroupPage=yes
; Windows' own controls, light or dark as Windows is set. Wider and taller than usual
; (120), so that the whole summary shows without scrolling (CurPageChanged).
WizardStyle=modern dynamic
WizardSizePercent=130,150
SetupIconFile={#Stage}\program\call-assistant.ico
; The dark green panel with the bars of the icon on the first and the last page, and the
; icon at the top right of the others (desktop/icon.py draws both).
WizardImageFile={#Stage}\panel.png
WizardSmallImageFile={#Stage}\small.png
; The same pictures in the dark, or Inno Setup shows its own there.
WizardImageFileDynamicDark={#Stage}\panel.png
WizardSmallImageFileDynamicDark={#Stage}\small.png

; Never let Windows close the program by itself: that could cut off a recording.
; The program is asked to end instead, and it refuses while it records (see the code
; at the end of this file).
CloseApplications=no
RestartApplications=no
SetupLogging=yes
Compression=lzma2
SolidCompression=yes
#ifdef Variant
OutputBaseFilename=LocalCallAssistant-{#PlainVersion}-Setup-{#Variant}
#else
OutputBaseFilename=LocalCallAssistant-{#PlainVersion}-Setup
#endif
; SIGNING: once there is a certificate, SignTool= belongs here, and SignedUninstaller=yes.

[Messages]
; A message of the installer has the name of the program, not "Setup" or "Uninstall".
SetupAppTitle={#AppName}
UninstallAppTitle={#AppName}
SetupWindowTitle=Install %1
UninstallAppFullTitle=Remove %1
WelcomeLabel1=Calls become transcripts, on your own computer
WelcomeLabel2={#AppName} turns a call into a transcript on this computer, and into a short summary if you want one. The app opens in a window of its own only when you ask it to, and asks before it ever uses your browser. It records nothing until you have confirmed that everyone in the call agreed, or that only you can be heard.%n%nThis only puts the program here. The first time you open it, it shows what it still needs for transcripts and asks before it downloads anything.
WizardSelectTasks=Icons
SelectTasksDesc=Where do you want to open {#AppName} from?
SelectTasksLabel2=It gets one in the Start menu, unless there is already something else with this name.
WizardReady=Summary
ClickNext=Nothing is changed until you choose Install.
ReadyLabel1=Nothing has been changed yet.
ReadyLabel2a=Choose Install to go ahead, or Back to change something.
ReadyLabel2b=Choose Install to go ahead.
WizardPreparing=Getting ready
PreparingDesc=Looking for a {#AppName} that is open.
WizardInstalling=Installing
InstallingLabel=Copying the files. Nothing is downloaded.
FinishedHeadingLabel={#AppName} is installed
FinishedLabel=You find it in the Start menu. The first time you open it, it leads you through the setup.
FinishedLabelNoIcons=You find it in the Start menu. The first time you open it, it leads you through the setup.
ClickFinish=
ConfirmUninstall=Remove %1 from this computer?%n%nIf it is open, it is closed first. While it records a call, nothing is removed. Your recordings, transcripts and settings stay.
UninstallStatusLabel=Removing the program and its icons.
UninstalledAll=%1 is removed.

[Tasks]
Name: "desktopicon"; Description: "Also put an icon on the desktop"; Flags: unchecked

[Files]
; Everything the installer brings is in the one folder "program". It is copied beside
; the program that is there, into "program.new". Only when all of it is in place do the
; two change names (ChangeOver), so the version before is never away while files are
; copied, and comes back whole if the new one does not load.
; The speech parts are beside it, in "parts", and are no part of this: an update does
; not touch them, and the program checks at its start whether they still fit.
Source: "{#Stage}\program\*"; DestDir: "{app}\program.new"; Flags: recursesubdirs createallsubdirs ignoreversion
#ifdef FailsHalfway
; Only in the installer that Test-Installer.ps1 uses to see an update fail after the
; files were copied: this file is not there.
Source: "{src}\not-there.bin"; DestDir: "{app}\program.new"; Flags: external
#endif
; Every file above with its checksum, and their number at its end. The same list is in
; the program folder (files.txt). This one is not copied: the code below reads it to see
; that each file is in place as it was built, before the new version counts (Loads).
Source: "{#Stage}\{#Manifest}"; Flags: dontcopy

[Icons]
; Never over an icon of that name that is not ours, and removed by the code below only
; while it is still ours.
Name: "{userprograms}\{#AppName}"; Filename: "{app}\program\python\pythonw.exe"; Parameters: "-m local_call_assistant.desktop"; WorkingDir: "{app}"; IconFilename: "{app}\program\call-assistant.ico"; AppUserModelID: "FriedrichHi.LocalCallAssistant"; Comment: "Turns a call into a transcript on this computer"; Flags: uninsneveruninstall; Check: MayPutIcon('{userprograms}')
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\program\python\pythonw.exe"; Parameters: "-m local_call_assistant.desktop"; WorkingDir: "{app}"; IconFilename: "{app}\program\call-assistant.ico"; AppUserModelID: "FriedrichHi.LocalCallAssistant"; Comment: "Turns a call into a transcript on this computer"; Flags: uninsneveruninstall; Tasks: desktopicon; Check: MayPutIcon('{userdesktop}')

[Run]
Filename: "{app}\program\python\pythonw.exe"; Parameters: "-m local_call_assistant.desktop"; WorkingDir: "{app}"; Description: "Open {#AppName} now"; Flags: postinstall nowait skipifsilent unchecked; Check: MayOpenNow

[InstallDelete]
; What Inno Setup leaves when it is cut off while it copies itself.
Type: files; Name: "{app}\is-*.tmp"

[UninstallDelete]
Type: files; Name: "{app}\is-*.tmp"
; What the program made inside its own folder: the downloaded speech parts and the
; files Python writes next to the code. Recordings and settings are never here; the
; code below refuses to go on if it finds any.
Type: filesandordirs; Name: "{app}\parts"
Type: filesandordirs; Name: "{app}\parts.part"
Type: filesandordirs; Name: "{app}\parts.old"
Type: filesandordirs; Name: "{app}\cache"
; The installer's own list names the folder that everything was copied to at first, so
; the program folder is named here, under each name it can have (see the code below).
Type: filesandordirs; Name: "{app}\program"
Type: filesandordirs; Name: "{app}\program.new"
Type: filesandordirs; Name: "{app}\program.old"
Type: filesandordirs; Name: "{app}\program.gone"
Type: dirifempty; Name: "{app}"

[Code]
#if VER < EncodeVer(6,7,0)
  #error Inno Setup 6.7 or newer is needed.
#endif
const
  // What "pythonw -m local_call_assistant.desktop --quit" answers (desktop/starter.py).
  StillRecording = 3;
  StillWorking = 4;
  StillEnding = 9;
  WindowEnded = 10;
  WindowEnding = 11;
  // Nothing of this installation was open, so nothing was ended.
  NotOpen = 8;
  NoAnswer = -1;
  // What this ends with when Windows went through with the installation but the new
  // version did not take its place. Then nothing of the new version is kept. Not one of
  // the numbers Inno Setup uses itself (0 to 8).
  NotCompleted = 20;
  // Held while this installs, updates or removes. Only one of them at a time, and
  // while it is held the program does not start (desktop/installed.py).
  MaintenanceMutex = '{#MaintenanceMutex}';
  AlreadyExists = 183;
  Gap = #13#10#13#10;
  // For opening a file: to read and write, shared with nobody.
  OpenReadWrite = 2;
  ShareExclusive = 16;
  // The names the program folder has on its way. The new version is copied to the first.
  // The version before waits under the second until the new one has loaded. The third
  // is for removing, so that a version kept for a repair is not touched by it.
  Coming = '.new';
  Before = '.old';
  Going = '.gone';
  // Every file of a version with its checksum, in its own folder (Build-Installer.ps1).
  FileList = '\files.txt';
  // How often a new name or a look at the files is tried, half a second apart. A virus
  // scanner may hold a file for a moment.
  Patience = 16;
  // How long a program that is just closing may take, in half seconds.
  ClosingTries = 20;
  // How long the program may take to answer when asked to end, in half seconds.
  AnswerTries = 180;
  // What putting the folders in order came to (Repair, Told).
  InOrder = 0;
  HeldOpen = 1;
  NameGone = 2;
  Unclear = 3;
  // What a text names as the next thing to do after an installation that did not happen.
  WithInstaller = 'start this installer again';
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{' + '{#AppId}' + '}_is1';

var
  Guard: THandle;
  // Began: this installer may change things from here on. Reached: Windows went through
  // with its part. NameLost, Damaged: there is nothing sound to open afterwards.
  // WasUpdate: a version was in its place when the new one came. LeftOver: what a first
  // installation that did not work brought could not all be deleted again.
  // Unproven: what is in the place was left by an earlier run and does not load.
  Began, Reached, WasOpen, HadWindow, CheckOpenNow, OpenedAgain, NameLost, Damaged, WasUpdate, LeftOver, Unproven: Boolean;
  // How Windows listed the program before this began (Remember).
  WasListed, HadVersion, HadNumbers: Boolean;
  OldVersion: String;
  OldMajor, OldMinor: Cardinal;
  ExitCode: Integer;

function CreateMutexW(Attributes: THandle; InitialOwner: Integer; Name: String): THandle;
  external 'CreateMutexW@kernel32.dll stdcall';
function CloseHandle(Handle: THandle): Integer;
  external 'CloseHandle@kernel32.dll stdcall';

function Part(Rest: String): String;
begin
  // The program folder, or what is in it, or the folder under one of its other names.
  Result := ExpandConstant('{app}\program') + Rest;
end;

function DataFolder(): String;
begin
  // Where recordings, transcripts and settings are (config.py). Never the program folder.
  Result := GetEnv('LCA_HOME');
  if Result = '' then
    Result := ExpandConstant('{localappdata}\local-call-assistant');
end;

function Hold(): Boolean;
var
  Error: Integer;
begin
  // True if this is the only installer, update or removal at work from now on.
  Result := True;
  if Guard <> 0 then
    Exit;
  Guard := CreateMutexW(0, 0, MaintenanceMutex);
  Error := DLLGetLastError();
  if (Guard <> 0) and (Error = AlreadyExists) then
  begin
    CloseHandle(Guard);
    Guard := 0;
  end;
  Result := (Guard <> 0);
end;

procedure LetGo();
begin
  if Guard <> 0 then
  begin
    CloseHandle(Guard);
    Guard := 0;
  end;
end;

function IsEmpty(Dir: String): Boolean;
var
  Found: TFindRec;
begin
  // Also true when there is no such folder. A folder that cannot be read is not empty.
  Result := True;
  if not DirExists(Dir) then
    Exit;
  if not FindFirst(Dir + '\*', Found) then
  begin
    Result := False;
    Exit;
  end;
  try
    repeat
      if (Found.Name <> '.') and (Found.Name <> '..') then
        Result := False;
    until (not Result) or (not FindNext(Found));
  finally
    FindClose(Found);
  end;
end;

function EndsWith(Text, Ending: String): Boolean;
begin
  Result := (Length(Text) >= Length(Ending)) and (Copy(Text, Length(Text) - Length(Ending) + 1, Length(Ending)) = Ending);
end;

function RenameSoon(Have, Want: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to Patience do
  begin
    Result := RenameFile(Have, Want);
    if Result then
      Exit;
    Sleep(500);
  end;
end;

// -- what runs ------------------------------------------------------------------------
// The proof that nothing of this installation runs is in two steps (MoveAside): the
// program folder gets another name, so that nothing new can start from it, and then its
// programs have to be free. Windows gives the folder of a running program another name
// without a word, but lets nobody write into the file of a program that runs.
// Nothing here ever ends a process: a recording runs in exactly such a process.

function Runtime(Folder: String; Names: TStringList): Boolean;
var
  Found: TFindRec;
  Pass: Integer;
  Name: String;
begin
  // The programs of a version, then the libraries of its Python: python*.exe, uv.exe,
  // python*.dll. uv downloads the speech parts, so a download counts as running too.
  // False if the folder cannot be read.
  Result := True;
  for Pass := 1 to 2 do
  begin
    if DirExists(Folder + '\python') then
    begin
      // Every folder has "." and "..", so finding nothing means that it cannot be read.
      if not FindFirst(Folder + '\python\*', Found) then
      begin
        Result := False;
        Exit;
      end;
      try
        repeat
          Name := Lowercase(Found.Name);
          if ((Found.Attributes and FILE_ATTRIBUTE_DIRECTORY) = 0) and (Pos('python', Name) = 1) and
             (((Pass = 1) and EndsWith(Name, '.exe')) or ((Pass = 2) and EndsWith(Name, '.dll'))) then
            Names.Add(Folder + '\python\' + Found.Name);
        until not FindNext(Found);
      finally
        FindClose(Found);
      end;
    end;
    if (Pass = 1) and FileExists(Folder + '\uv\uv.exe') then
      Names.Add(Folder + '\uv\uv.exe');
  end;
end;

function Unused(Folder: String; HowOften: Integer): Boolean;
var
  Names: TStringList;
  Stream: TFileStream;
  I, J: Integer;
begin
  // Whether no program of the version in this folder runs. Nothing is written: Windows
  // refuses already to open the file of a running program for that.
  Result := False;
  Names := TStringList.Create;
  try
    if not Runtime(Folder, Names) then
      Exit;
    for J := 1 to HowOften do
    begin
      Result := True;
      for I := 0 to Names.Count - 1 do
        try
          Stream := TFileStream.Create(Names[I], OpenReadWrite or ShareExclusive);
          Stream.Free;
        except
          Result := False;
          if J = HowOften then
            Log('In use: ' + Names[I]);
        end;
      if Result then
        Exit;
      if J < HowOften then
        Sleep(500);
    end;
  finally
    Names.Free;
  end;
end;

function Discard(Folder: String): Boolean;
var
  Names: TStringList;
  I, J: Integer;
begin
  // Deletes a version for good. Its programs go first, one by one: Windows does not
  // delete the file of a running program, so one that began in the last moment stops
  // this, and what was deleted before that comes back. True also if there is no such folder.
  Result := True;
  if not DirExists(Folder) then
    Exit;
  Names := TStringList.Create;
  try
    Result := Runtime(Folder, Names);
    for I := 0 to Names.Count - 1 do
      if Result then
        Result := CopyFile(Names[I], Names[I] + '.keep', False);
    for I := 0 to Names.Count - 1 do
      if Result and (not DeleteFile(Names[I])) then
      begin
        Log('Still in use, so it stays: ' + Names[I]);
        Result := False;
      end;
    if not Result then
      for J := 0 to Names.Count - 1 do
        if FileExists(Names[J]) then
          DeleteFile(Names[J] + '.keep')
        else if not RenameFile(Names[J] + '.keep', Names[J]) then
          Log('Could not put back ' + Names[J]);
  finally
    Names.Free;
  end;
  for I := 1 to 10 do
    if Result and DirExists(Folder) and (not DelTree(Folder, True, True, True)) then
      Sleep(500);
  if Result and DirExists(Folder) then
  begin
    Log('Some files are left in ' + Folder);
    Result := False;
  end;
end;

function Whole(Folder, List: String): Boolean;
var
  Lines: TArrayOfString;
  I, Count: Integer;
  Path: String;
begin
  // Whether every file of the list is in this folder as it was built. Windows offers to
  // skip a file it cannot copy, and a power cut can leave half a version; neither may
  // ever count. The last line of a list says how many lines are before it, so a list
  // that was cut off does not pass. This needs no Python: a damaged version cannot be
  // trusted to check itself.
  Result := False;
  try
    if (not LoadStringsFromFile(List, Lines)) or (GetArrayLength(Lines) < 2) then
    begin
      Log('The list of files could not be read: ' + List);
      Exit;
    end;
    Count := GetArrayLength(Lines) - 1;
    if Lines[Count] <> 'end ' + IntToStr(Count) then
    begin
      Log('The list of files is not whole: ' + List);
      Exit;
    end;
    for I := 0 to Count - 1 do
    begin
      // 64 figures of the checksum, a space, the path below the program folder.
      Path := Folder + '\' + Copy(Lines[I], 66, Length(Lines[I]));
      if (Length(Lines[I]) < 66) or (not FileExists(Path)) or (CompareText(GetSHA256OfFile(Path), Copy(Lines[I], 1, 64)) <> 0) then
      begin
        Log('Not in place as it was built: ' + Path);
        Exit;
      end;
    end;
    Result := True;
  except
    Log('The files could not be checked: ' + GetExceptionMessage);
  end;
end;

function Imports(): Boolean;
var
  Code: Integer;
begin
  // Whether the program in its place loads. Only what works without the speech parts:
  // an installation that has none yet is not damaged. -B: Python writes nothing into
  // the program folder. Always asked of the folder "program": the program knows itself
  // by that name (desktop/installed.py).
  Result := Exec(Part('\python\python.exe'), '-B -c "import local_call_assistant.desktop.starter, local_call_assistant.web.app, local_call_assistant.cli"',
    ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
  if not Result then
    Log('The program does not load.');
end;

procedure PutBackIn(Dir: String);
var
  Found: TFindRec;
  Kept, Name: String;
begin
  // Deleting a version keeps its programs aside until all of them are free (Discard).
  // If that was cut off, each one that is missing gets its name back. A copy whose
  // program is there stays as it is: which of the two is good is not known here, and
  // the check that follows only looks at the one with the name.
  if not FindFirst(Dir + '\*.keep', Found) then
    Exit;
  try
    repeat
      Kept := Dir + '\' + Found.Name;
      Name := Copy(Kept, 1, Length(Kept) - Length('.keep'));
      if (not FileExists(Name)) and (not RenameFile(Kept, Name)) then
        Log('Could not put back ' + Name);
    until not FindNext(Found);
  finally
    FindClose(Found);
  end;
end;

function Sound(Folder: String): Boolean;
begin
  // Whether a version under one of the other names may take the place again: every file
  // of its own list is there as it was built. A version that was being deleted, or that
  // a power cut left half copied, does not pass.
  PutBackIn(Folder + '\python');
  PutBackIn(Folder + '\uv');
  Result := Whole(Folder, Folder + FileList);
end;

function MoveAside(Name: String): Boolean;
begin
  // Gives the program folder another name, but only keeps it that way if nothing runs
  // in it. It is looked at where it is first: a program that runs is never left without
  // its folder, not even for a moment. A recording could be saved in just that moment.
  Result := Unused(Part(''), Patience) and RenameSoon(Part(''), Part(Name));
  if Result and (not Unused(Part(Name), Patience)) then
  begin
    RenameSoon(Part(Name), Part(''));
    Result := False;
  end;
end;

function Repair(): Integer;
begin
  // What a power cut can leave: no version in its place, or two. Then the good one gets
  // the place. Nothing of the program may run when this is asked.
  Result := InOrder;
  // It went off while the program was being removed, and somebody wants it again. Only
  // a version that is still whole comes back. What is left of one that is not goes with
  // the other things an earlier run left (WhyNotNow), and the new version is installed.
  if (not DirExists(Part(''))) and (not DirExists(Part(Before))) and DirExists(Part(Going)) and Sound(Part(Going)) then
    if not RenameSoon(Part(Going), Part('')) then
      Result := NameGone;
  // Nothing is left but a new version that never took its place. If it is whole, it is
  // all there is, so it gets the place before anything is copied again. One that was
  // only half copied goes with what an earlier run left (WhyNotNow).
  if (Result = InOrder) and (not DirExists(Part(''))) and (not DirExists(Part(Before))) and (not DirExists(Part(Going)))
     and DirExists(Part(Coming)) and Sound(Part(Coming)) then
  begin
    if not RenameSoon(Part(Coming), Part('')) then
      Result := NameGone
    else if not Imports() then
    begin
      // It stays, because it is all there is. But it never passed its check, so if the
      // version that is copied now does not take the place either, nobody is told that
      // a version that works is back (CurStepChanged).
      Log('What an earlier run left is whole, but it does not load.');
      Unproven := True;
    end;
  end;
  if (Result <> InOrder) or (not DirExists(Part(Before))) then
    Exit;
  if DirExists(Part('')) then
  begin
    // Checked against its own list first; only a version that is whole is run at all.
    if Whole(Part(''), Part(FileList)) and Imports() then
    begin
      // Only cleaning up was left to do.
      if not Discard(Part(Before)) then
        Result := HeldOpen;
      Exit;
    end;
    // The one in its place does not pass. The one from before only takes the place if
    // it is whole itself. If neither is, nothing is touched: a file that cannot be read
    // at this moment is no proof that a version is damaged.
    if not Sound(Part(Before)) then
    begin
      Log('Neither version passes its check. Nothing is changed.');
      Result := Unclear;
      Exit;
    end;
    Log('The version in its place is damaged; the one from before comes back.');
    if not (Discard(Part(Coming)) and MoveAside(Coming)) then
    begin
      Result := HeldOpen;
      if not DirExists(Part('')) then
        Result := NameGone;
      Exit;
    end;
  end
  else if not Sound(Part(Before)) then
  begin
    // Nothing is in the place, and what is left of the version before is not whole. It
    // stays aside; it goes when a new version has taken the place (CurStepChanged).
    Log('The version from before is not whole and stays aside.');
    Exit;
  end;
  if not RenameSoon(Part(Before), Part('')) then
    Result := NameGone;
end;

function Inside(Path: String): Boolean;
begin
  // Whether a place the settings name lies in the program folder.
  Result := (Path <> '') and (Pos(Lowercase(AddBackslash(ExpandConstant('{app}'))), Lowercase(AddBackslash(ExpandFileName(Path)))) = 1);
end;

function AskToEnd(): Integer;
var
  Python, Answer: String;
  Text: AnsiString;
  Code, Tries: Integer;
begin
  // Ask the program of this installation to end. It refuses while it records. 0: it was
  // open and has ended. StillEnding: it took the request and needs longer than the
  // program waits for. NotOpen: it was not open, or what is open was started from
  // somewhere else and is left alone. Any other answer is not trusted; then only the
  // look at the files counts (Unused). The answer comes in a file, so that this never
  // waits longer than AnswerTries for a program that hangs.
  // -B: Python writes nothing into the program folder while it answers.
  Result := NotOpen;
  Python := Part('\python\pythonw.exe');
  if not FileExists(Python) then
    Exit;
  Answer := ExpandConstant('{tmp}\answer.txt');
  DeleteFile(Answer);
  Result := NoAnswer;
  if Exec(Python, '-B -m local_call_assistant.desktop --quit --answer "' + Answer + '"', ExpandConstant('{app}'), SW_HIDE, ewNoWait, Code) then
    for Tries := 1 to AnswerTries do
    begin
      if LoadStringFromFile(Answer, Text) and (Trim(String(Text)) <> '') then
      begin
        Result := StrToIntDef(Trim(String(Text)), NoAnswer);
        Break;
      end;
      Sleep(500);
    end;
  Log('Asked the program to end. Its answer: ' + IntToStr(Result));
end;

function IsDataFolder(Dir: String): Boolean;
var
  Signs: Integer;
begin
  // The folder with recordings has these side by side (storage/spool.py, config.py).
  // Two of them are enough: one that was copied back may be incomplete.
  Signs := 0;
  if DirExists(Dir + '\recordings') then Signs := Signs + 1;
  if DirExists(Dir + '\manifests') then Signs := Signs + 1;
  if DirExists(Dir + '\locks') then Signs := Signs + 1;
  if DirExists(Dir + '\consent') then Signs := Signs + 1;
  if FileExists(Dir + '\config.toml') then Signs := Signs + 1;
  Result := (Signs >= 2);
end;

function DataFolderIn(Dir: String): String;
var
  Found: TFindRec;
begin
  // The folder with recordings somewhere inside Dir, or nothing. It goes by what is in
  // a folder, not by its name or by what the settings say today. A folder that cannot
  // be looked into counts too: nothing is removed that was not seen.
  Result := '';
  if not DirExists(Dir) then
    Exit;
  if IsDataFolder(Dir) then
  begin
    Result := Dir;
    Exit;
  end;
  if not FindFirst(Dir + '\*', Found) then
  begin
    Result := Dir;
    Exit;
  end;
  try
    repeat
      if ((Found.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0) and (Found.Name <> '.') and (Found.Name <> '..') then
        Result := DataFolderIn(Dir + '\' + Found.Name);
    until (Result <> '') or (not FindNext(Found));
  finally
    FindClose(Found);
  end;
end;

procedure OpenAgain();
var
  Args: String;
  Code: Integer;
begin
  // The program was open and this closed it: it is opened again, also when nothing came
  // of the installation. Never when its folder lost its name, or when the version in
  // its place is not one that worked: then there is nothing sound to open, and nothing
  // more is said about it. It does not start while the lock is held, so that goes first.
  if (not WasOpen) or OpenedAgain or NameLost or Damaged then
    Exit;
  if (not FileExists(Part('\python\pythonw.exe'))) or (not FileExists(Part('\app\local_call_assistant\__init__.py'))) then
    Exit;
  WasOpen := False;
  LetGo();
  // -B: what this starts writes nothing next to the code or the speech parts, so that
  // after an update that did not happen everything is as it was, byte for byte.
  Args := '-B -m local_call_assistant.desktop';
  if not HadWindow then
  begin
    Args := Args + ' --background';
    Log('Restoring in the background without a window.');
  end;
  OpenedAgain := Exec(Part('\python\pythonw.exe'), Args, ExpandConstant('{app}'), SW_SHOWNORMAL, ewNoWait, Code);
  if OpenedAgain then
    Log('The program was open before, so it is opened again.')
  else
    Log('The program was open before, but it could not be opened again.');
end;

// -- what is said -----------------------------------------------------------------------
// Each text says what happened, what stayed as it was and what to do.

function Told(Found: Integer; Again: String): String;
begin
  Result := '';
  if Found = HeldOpen then
    Result := '{#AppName} is still open, or it does not answer.' + Gap + 'Nothing was changed.' + Gap + 'Close its window, then ' + Again + '. If no window is open, restart the computer first.'
  else if Found = NameGone then
  begin
    // Without its folder it cannot start, and there is nothing to open.
    NameLost := True;
    Result := 'Windows did not give the folder of {#AppName} its name back, so it does not start right now.' + Gap + 'Your recordings and settings were not touched.' + Gap + 'Restart the computer, then ' + Again + '.';
    // The next run puts the folder back, but nobody opens the program then.
    if WasOpen and (Again = WithInstaller) then
      Result := Result + ' It was open before, so open it again afterwards.';
  end
  else if Found = Unclear then
    Result := 'Two versions of {#AppName} are in its folder, and neither passes its check.' + Gap + 'Nothing was changed.' + Gap + 'Restart the computer, then ' + Again + '. If this comes again, remove {#AppName} in Windows'' settings (Apps, Installed apps) and install it again. Your recordings stay.';
end;

function EarlierNote(Name: String): Boolean;
var
  Lines: TArrayOfString;
begin
  // The note that the installer before this one left in a version it installed: two
  // lines, the id of this program, then its name with a version. A file of that name
  // with anything else in it is somebody's.
  Result := LoadStringsFromFile(Name, Lines) and (GetArrayLength(Lines) = 2) and (Lines[0] = '{#AppId}')
            and (Pos('{#AppName} ', Lines[1]) = 1) and (Length(Lines[1]) <= Length('{#AppName} ') + 40);
end;

function Ours(Folder: String): Boolean;
var
  Found: TFindRec;
  Name: String;
  IsFolder, Known: Boolean;
begin
  // Whether a folder with one of the program's names holds a version of this program,
  // or what is left of one, and nothing else. Such a folder is deleted whole, so
  // anything at its top that the installer does not bring is taken for somebody's:
  // a copy of recordings, a file with settings, a folder of any other name, and also
  // a folder that has the name of one of the installer's files. Also true if there is
  // no such folder. A folder that cannot be read is not taken for ours.
  Result := True;
  if not DirExists(Folder) then
    Exit;
  Result := False;
  if not FindFirst(Folder + '\*', Found) then
    Exit;
  Result := True;
  try
    repeat
      Name := Lowercase(Found.Name);
      IsFolder := (Found.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0;
      // Every name the installer puts at the top of a version (Build-Installer.ps1):
      // three folders and six files. Then what Windows leaves when copying is cut off,
      // and the note that the installer before this one wrote (installation.txt).
      if IsFolder then
        Known := (Name = '.') or (Name = '..') or (Name = 'python') or (Name = 'app') or (Name = 'uv')
      else
        Known := (Name = 'files.txt') or (Name = 'call-assistant.ico') or (Name = 'requirements.txt')
                 or (Name = 'requirements-gpu.txt') or (Name = 'license.txt') or (Name = 'third-party.md')
                 or ((Name = 'installation.txt') and EarlierNote(Folder + '\' + Found.Name))
                 or ((Pos('is-', Name) = 1) and EndsWith(Name, '.tmp'));
      if not Known then
      begin
        Log('Not from the installer: ' + Folder + '\' + Found.Name);
        Result := False;
      end;
    until not FindNext(Found);
  finally
    FindClose(Found);
  end;
end;

function FileInTheWay(Again: String): String;
var
  Names: TArrayOfString;
  I: Integer;
begin
  // A plain file with the name of one of the folders. No folder can take its place,
  // and it is not the installer's to delete.
  Result := '';
  SetArrayLength(Names, 4);
  Names[0] := '';
  Names[1] := Coming;
  Names[2] := Before;
  Names[3] := Going;
  for I := 0 to 3 do
    if FileExists(Part(Names[I])) then
      Result := 'There is a file where {#AppName} needs a folder:' + #13#10 + Part(Names[I]) + Gap + 'Nothing was changed.' + Gap + 'Move it somewhere else, then ' + Again + '.';
  // Each of the four is deleted whole at some point, here or when removing. What is in
  // one of them and did not come with the installer is somebody's.
  for I := 0 to 3 do
    if (Result = '') and (not Ours(Part(Names[I]))) then
      Result := 'This folder has things in it that {#AppName} did not put there:' + #13#10 + Part(Names[I]) + Gap + 'Nothing was changed.' + Gap + 'Move them somewhere else, then ' + Again + '.';
end;

function FolderTrouble(Again: String; Installing: Boolean): String;
var
  Here, Place, Listed: String;
  Old, New: Int64;
begin
  // Is this folder ours? A folder with something in it is only used if Windows lists it
  // as this program's own installation. Nothing in a folder of somebody else is run,
  // moved or deleted, and the program is installed in one folder only.
  Result := '';
  Here := RemoveBackslashUnlessRoot(ExpandConstant('{app}'));
  if RegKeyExists(HKA, UninstallKey) then
  begin
    Place := '';
    if (not RegQueryStringValue(HKA, UninstallKey, 'Inno Setup: App Path', Place)) or (Place = '') then
    begin
      if Installing then
        Result := 'Windows lists {#AppName} as installed, but not in which folder.' + Gap + 'Nothing was changed.' + Gap + 'Remove {#AppName} in Windows'' settings (Apps, Installed apps), then ' + Again + '. Your recordings stay.';
    end
    else if CompareText(RemoveBackslashUnlessRoot(Place), Here) <> 0 then
    begin
      if Installing then
        Result := '{#AppName} is already installed in another folder:' + #13#10 + Place + Gap + 'Nothing was changed.' + Gap + 'Remove it first in Windows'' settings (Apps, Installed apps), then ' + Again + '. Your recordings stay.'
      else
        // Removing takes the line out of Windows' list. It must not take the line of
        // an installation in another folder.
        Result := 'Windows lists {#AppName} in another folder:' + #13#10 + Place + Gap + 'Nothing was changed.' + Gap + 'Remove it in Windows'' settings (Apps, Installed apps). If this folder here is a copy, delete it yourself.';
    end
    else if Installing and RegQueryStringValue(HKA, UninstallKey, 'DisplayVersion', Listed) and StrToVersion(Listed, Old)
            and StrToVersion('{#WindowsVersion}', New) and (ComparePackedVersion(Old, New) > 0) then
      Result := 'A newer version is already installed: ' + Listed + Gap + 'Nothing was changed.' + Gap + 'If you want the older one, remove the newer one first in Windows'' settings (Apps, Installed apps). Your recordings stay.';
  end
  else if Installing and (not IsEmpty(Here)) then
    Result := 'This folder has other things in it, and Windows does not list {#AppName} as installed there:' + #13#10 + Here + Gap + 'Nothing was changed.' + Gap + 'Move or delete that folder, then ' + Again + '. Your recordings are not kept in it.';
end;

function KeptInside(Again: String): String;
var
  Kept: String;
begin
  // Recordings and settings must never be where an update or the removal replaces things.
  Result := '';
  Kept := DataFolderIn(ExpandConstant('{app}'));
  if (Kept = '') and Inside(GetEnv('LCA_HOME')) then
    Kept := GetEnv('LCA_HOME');
  if (Kept = '') and Inside(GetEnv('LCA_CONFIG')) then
    Kept := GetEnv('LCA_CONFIG');
  if Kept <> '' then
    Result := 'Recordings or settings are kept inside the program folder, or a folder there cannot be read:' + #13#10 + Kept + Gap + 'Nothing was changed.' + Gap + 'Move them to another place, then ' + Again + '.';
end;

function AskAndWait(Again: String): String;
var
  Code: Integer;
begin
  // Empty: nothing of this installation runs, or it was asked to end and has ended.
  // Only a program that runs is asked; one started from somewhere else is not this
  // one's business. Whatever it answers, the look at the files follows.
  Result := '';
  if Unused(Part(''), 1) then
    Exit;
  Code := AskToEnd();
  // Only a program that this closed is opened again afterwards. One that took the
  // request and is gone a little later was closed by this too.
  // Before beta 9, a running program could not say whether its page was open.
  HadWindow := (Code = WindowEnded) or (Code = WindowEnding);
  if Code = WindowEnded then Code := 0;
  if Code = WindowEnding then Code := StillEnding;
  WasOpen := (Code = 0) or (Code = StillEnding);
  if Code = StillRecording then
    Result := 'A recording is running.' + Gap + 'Nothing was changed, and the recording goes on.' + Gap + 'Stop and save the recording in {#AppName}, then ' + Again + '.'
  else if Code = StillWorking then
    Result := '{#AppName} is at work: it writes a transcript or a summary, or it downloads its speech parts.' + Gap + 'Nothing was changed, and the work goes on.' + Gap + 'Wait until it is done, then ' + Again + '.'
  else if not Unused(Part(''), ClosingTries) then
  begin
    if Code = StillEnding then
    begin
      // It ends by itself. Nothing is opened beside the one that is on its way out, and
      // nobody is told to close a window that is closing.
      WasOpen := False;
      Result := '{#AppName} was asked to close and is still finishing something.' + Gap + 'Nothing was changed.' + Gap + 'Wait a minute, then ' + Again + '.';
    end
    else
      Result := Told(HeldOpen, Again);
  end;
end;

function WhyNotNow(Again: String; Installing: Boolean): String;
var
  Found: Integer;
begin
  // Empty: the program is closed and stays closed, nothing of the user's is in the way,
  // and what an earlier installation left is in order. Otherwise the text says what
  // happened, what stayed as it was and what to do. What needs no change is looked at
  // first; nothing is closed or moved before all of that is clear.
  Result := '';
  WasOpen := False;
  OpenedAgain := False;
  NameLost := False;
  if not Hold() then
  begin
    Result := 'Another installation, update or removal of {#AppName} is running.' + Gap + 'Nothing was changed.' + Gap + 'Wait until it is finished, then ' + Again + '.';
    Exit;
  end;
  Result := FolderTrouble(Again, Installing);
  if Result = '' then
    Result := KeptInside(Again);
  if Result = '' then
    Result := FileInTheWay(Again);
  Found := InOrder;
  // Without a program in its place there is nothing to ask, so the version that a power
  // cut left under another name gets its name back first.
  if (Result = '') and Installing and (not DirExists(Part(''))) then
    Found := Repair();
  if (Result = '') and (Found = InOrder) then
    Result := AskAndWait(Again);
  if (Result = '') and (Found = InOrder) and Installing then
    Found := Repair();
  if (Result = '') and (Found = InOrder) and Installing and DirExists(Part('')) then
  begin
    // There and back: the proof that nothing runs, before anything is copied.
    if MoveAside(Before) then
    begin
#ifndef LosesTheName
      RenameSoon(Part(Before), Part(''));
#endif
    end
    else
      Found := HeldOpen;
    if not DirExists(Part('')) then
      Found := NameGone;
  end;
  // What an earlier run copied and never used goes. What a removal or a version before
  // left stays until a new version has taken the place (CurStepChanged): as long as
  // nothing else works, it may be the only thing that can still be put back.
  if (Result = '') and (Found = InOrder) and Installing and (not Discard(Part(Coming))) then
    Found := HeldOpen;
  if Result = '' then
    Result := Told(Found, Again);
  if Result <> '' then
  begin
    OpenAgain();
    LetGo();
  end;
end;

procedure Remember();
begin
  // How Windows lists the program now, to put that back if the new version does not
  // take its place after Windows has taken the installation for done.
  WasListed := RegKeyExists(HKA, UninstallKey);
  HadVersion := RegQueryStringValue(HKA, UninstallKey, 'DisplayVersion', OldVersion);
  HadNumbers := RegQueryDWordValue(HKA, UninstallKey, 'MajorVersion', OldMajor) and RegQueryDWordValue(HKA, UninstallKey, 'MinorVersion', OldMinor);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  // A text here stops the installation before anything is copied.
  Result := '';
  // First of all the list: a full disk would show here, and nothing was closed yet.
  try
    ExtractTemporaryFile('{#Manifest}');
  except
    Result := 'The installer could not unpack its list of files:' + #13#10 + GetExceptionMessage + Gap + 'Nothing was changed.' + Gap + 'Make room on the disk, then start this installer again.';
    Exit;
  end;
  Result := WhyNotNow(WithInstaller, True);
  if Result <> '' then
  begin
    Log('Not installed: ' + Result);
    Exit;
  end;
  Remember();
  Began := True;
end;

function Loads(): Boolean;
var
  List: String;
begin
  // Whether the new version is all there and works: every file as this installer
  // brought it, its own list the same as the installer's, and it loads.
  Result := False;
  List := ExpandConstant('{tmp}\{#Manifest}');
  try
    Result := Whole(Part(''), List)
      and (CompareText(GetSHA256OfFile(Part(FileList)), GetSHA256OfFile(List)) = 0)
      and Imports();
  except
    Log('The new version could not be checked: ' + GetExceptionMessage);
  end;
end;

function ChangeOver(): Boolean;
var
  Old, Free: Boolean;
begin
  // The new version takes the place of the one before. False if it did not; then the
  // one before is back in its place, unless Windows did not give it its name back.
  Result := False;
  Old := DirExists(Part(''));
  Free := True;
  if Old then
  begin
    Free := MoveAside(Before);
    if (not Free) and DirExists(Part('')) then
      Exit;
  end;
  Result := Free and RenameSoon(Part(Coming), Part('')) and Loads();
  if Result or (not Old) then
    Exit;
  if DirExists(Part('')) then
    RenameSoon(Part(''), Part(Coming));
#ifndef LosesTheNameAtTheEnd
  if DirExists(Part(Coming)) and (not DirExists(Part(''))) then
    RenameSoon(Part(Before), Part(''));
#endif
end;

function IconFile(Folder: String): String;
begin
  Result := ExpandConstant(Folder) + '\{#AppName}.lnk';
end;

function OwnIcon(Icon: String): Boolean;
var
  Shell, Link: Variant;
  Target: String;
begin
  // Whether the icon opens something in this program's folder.
  Result := False;
  try
    Shell := CreateOleObject('WScript.Shell');
    Link := Shell.CreateShortcut(Icon);
    Target := Link.TargetPath;
    Result := (Pos(Lowercase(ExpandConstant('{app}\')), Lowercase(Target)) = 1);
  except
    Log('Could not read the icon ' + Icon + ': ' + GetExceptionMessage);
  end;
end;

function MayPutIcon(Folder: String): Boolean;
var
  Base: String;
begin
  // Nothing of that name yet, or an icon of ours. Windows has other kinds of icon with
  // the same name, and writing ours would delete them, so they are a reason not to.
  Base := ExpandConstant(Folder) + '\{#AppName}';
  Result := not (FileExists(Base + '.url') or FileExists(Base + '.pif') or DirExists(Base) or DirExists(Base + '.lnk'));
  if Result and FileExists(Base + '.lnk') then
    Result := OwnIcon(Base + '.lnk');
end;

procedure RemoveOwnIcon(Folder: String);
begin
  if FileExists(IconFile(Folder)) and OwnIcon(IconFile(Folder)) then
    DeleteFile(IconFile(Folder));
end;

procedure ListAsBefore();
begin
  // Windows has taken the installation for done and lists the new version. The version
  // before is the one that is there, so Windows lists that one again.
  if HadVersion then
    RegWriteStringValue(HKA, UninstallKey, 'DisplayVersion', OldVersion);
  if HadNumbers then
  begin
    RegWriteDWordValue(HKA, UninstallKey, 'MajorVersion', OldMajor);
    RegWriteDWordValue(HKA, UninstallKey, 'MinorVersion', OldMinor);
    RegWriteDWordValue(HKA, UninstallKey, 'VersionMajor', OldMajor);
    RegWriteDWordValue(HKA, UninstallKey, 'VersionMinor', OldMinor);
  end;
end;

function CanGo(Name: String): Boolean;
var
  Stream: TFileStream;
begin
  // Whether nothing holds this file, so that it can be deleted. One that is not there
  // can go too.
  Result := True;
  if not FileExists(Name) then
    Exit;
  try
    Stream := TFileStream.Create(Name, OpenReadWrite or ShareExclusive);
    Stream.Free;
  except
    Result := False;
  end;
end;

function TakeBack(): Boolean;
begin
  // A first installation that did not work leaves nothing that could be opened. True
  // if all of it is gone again. While something is left, Windows keeps its line and the
  // removal, so that the rest can be removed there.
  Log('Taking the installation back.');
  Result := Discard(Part(''));
  if not Discard(Part(Coming)) then
    Result := False;
  if WasListed then
  begin
    // Windows listed the program here before, without a version in its place.
    ListAsBefore();
    Exit;
  end;
  RemoveOwnIcon('{userprograms}');
  RemoveOwnIcon('{userdesktop}');
  if not Result then
    Exit;
  // The removal has two files and only works with both. If one of them is held open
  // right now, both stay. (Something can still take hold of one between this look
  // and the deleting; then the folder and the line in the Windows app list stay.)
  if not (CanGo(ExpandConstant('{app}\unins000.exe')) and CanGo(ExpandConstant('{app}\unins000.dat'))) then
  begin
    Log('The removal is held open, so it stays, and so does the line in the Windows app list.');
    Result := False;
    Exit;
  end;
  DeleteFile(ExpandConstant('{app}\unins000.exe'));
  DeleteFile(ExpandConstant('{app}\unins000.dat'));
  RemoveDir(ExpandConstant('{app}'));
  if DirExists(ExpandConstant('{app}')) then
  begin
    // Windows keeps its line: with it the next run of the installer is let into this
    // folder and clears up what is left.
    Log('Some files of the installer are left in ' + ExpandConstant('{app}'));
    Result := False;
    Exit;
  end;
  // Windows must not list something that is not there.
  RegDeleteKeyIncludingSubkeys(HKA, UninstallKey);
  if RegKeyExists(HKA, UninstallKey) then
  begin
    Log('The line in the Windows app list could not be taken away.');
    Result := False;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Update: Boolean;
  Previous, FirstWithWindow: Int64;
begin
  if CurStep <> ssPostInstall then
    Exit;
  // Windows went through with its part: every file is copied beside the program.
  Reached := True;
  Update := DirExists(Part(''));
  WasUpdate := Update;
  if ChangeOver() then
  begin
    // Let Finish open the page once. Leave silent updates and rollbacks alone.
    if WasOpen and (not HadWindow) and (not WizardSilent) and HadVersion
        and StrToVersion(OldVersion, Previous) and StrToVersion('0.2.0.39', FirstWithWindow)
        and (ComparePackedVersion(Previous, FirstWithWindow) < 0) then
    begin
      CheckOpenNow := True;
      WasOpen := False;
    end;
    // What stays of the version before, the next run takes away (Repair).
    Discard(Part(Before));
    Discard(Part(Going));
  end
  else
  begin
    ExitCode := NotCompleted;
    Log('The new version did not take its place. Nothing of it is kept.');
    if not Update then
    begin
      LeftOver := not TakeBack();
      if LeftOver then
        SuppressibleMsgBox('{#AppName} could not be installed: some of its files are missing or damaged, and some of them could not be deleted again.' + Gap + 'Nothing was started. Your recordings and settings were not changed.' + Gap + 'Restart the computer, then start this installer again.', mbError, MB_OK, IDOK)
      else
        SuppressibleMsgBox('{#AppName} could not be installed: some of its files are missing or damaged.' + Gap + 'Nothing was started. Your recordings and settings were not changed.' + Gap + 'A virus scanner may have taken the files. Look at what it says, then start this installer again.', mbError, MB_OK, IDOK);
    end
    else if DirExists(Part(Before)) or (not DirExists(Part(''))) then
    begin
      // The version before is not back in its place: it is beside it, or nothing is in
      // the place at all. Nothing more is deleted, because what is still there may be
      // all there is. The next run finds out what is good (Repair). Windows lists the
      // version before again: that is the one the next run puts back.
      ListAsBefore();
      Damaged := True;
      if DirExists(Part(Before)) and (not DirExists(Part(''))) then
        SuppressibleMsgBox(Told(NameGone, WithInstaller), mbError, MB_OK, IDOK)
      else
        SuppressibleMsgBox('The version from before could not be put back, so {#AppName} does not start right now.' + Gap + 'Your recordings and settings were not touched.' + Gap + 'Restart the computer, then start this installer again.', mbError, MB_OK, IDOK);
    end
    else
    begin
      // The version before is in its place, and nothing of it is left beside it.
      Discard(Part(Coming));
      ListAsBefore();
      if Unproven then
      begin
        Damaged := True;
        SuppressibleMsgBox('{#AppName} could not be installed, and what an earlier try left in its folder does not start either.' + Gap + 'Your recordings and settings were not touched.' + Gap + 'Restart the computer, then start this installer again. If this comes again, remove {#AppName} in Windows'' settings (Apps, Installed apps) and install it again. Your recordings stay.', mbError, MB_OK, IDOK);
      end
      else
        SuppressibleMsgBox('The new version could not take its place, so the version from before is still there and works as it did.' + Gap + 'Your recordings and settings were not changed.' + Gap + 'Start this installer again. If it happens again, restart the computer first.', mbError, MB_OK, IDOK);
    end;
  end;
  // Release the lock before either OpenAgain or the last page starts the program.
  LetGo();
  OpenAgain();
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = wpReady then
  begin
    // The summary is read, not scrolled: lines wrap, and there is a bar only before an
    // update, whose summary is four lines longer.
    WizardForm.ReadyMemo.WordWrap := True;
    if FileExists(Part('\python\python.exe')) then
      WizardForm.ReadyMemo.ScrollBars := ssVertical
    else
      WizardForm.ReadyMemo.ScrollBars := ssNone;
  end;
  if (CurPageID = wpFinished) and CheckOpenNow and (WizardForm.RunList.Items.Count > 0) then
    WizardForm.RunList.Checked[0] := True;
  if (CurPageID = wpFinished) and (ExitCode <> 0) then
  begin
    // It has just been told why. This page must not say that all went well.
    WizardForm.FinishedHeadingLabel.Caption := '{#AppName} was not installed';
    WizardForm.FinishedLabel.Caption := 'Nothing new is on this computer. Your recordings and settings were not changed.';
    if LeftOver then
      WizardForm.FinishedLabel.Caption := 'Some of its files could not be deleted again. Restart the computer, then start this installer again. Your recordings and settings were not changed.'
    else if Damaged then
    begin
      WizardForm.FinishedHeadingLabel.Caption := '{#AppName} does not start right now';
      WizardForm.FinishedLabel.Caption := 'Restart the computer, then start this installer again. Your recordings and settings were not touched.';
    end
    else if WasUpdate then
    begin
      WizardForm.FinishedHeadingLabel.Caption := '{#AppName} was not updated';
      WizardForm.FinishedLabel.Caption := 'The version from before is still there and works as it did. Your recordings and settings were not changed.' + Gap + 'To try again, start this installer again. If it happens again, restart the computer first.';
    end;
    // The labels have the size of the words they had before.
    WizardForm.FinishedHeadingLabel.AdjustHeight;
    WizardForm.FinishedLabel.Top := WizardForm.FinishedHeadingLabel.Top + WizardForm.FinishedHeadingLabel.Height + ScaleY(12);
    WizardForm.FinishedLabel.AdjustHeight;
  end;
end;

function GetCustomSetupExitCode(): Integer;
begin
  // Also without a window, whoever started this learns that nothing was installed.
  Result := ExitCode;
end;

procedure DeinitializeSetup();
begin
  // Always called at the end, also after an error or a cancel. The program itself was
  // never away; only what was copied beside it goes.
  if Began and (not Reached) then
  begin
    Discard(Part(Coming));
    RemoveDir(ExpandConstant('{app}'));
  end;
  // Back as it was: then also open, if it was. Never next to something half done.
  OpenAgain();
  LetGo();
end;

function ModelsFolder(): String;
var
  Found: TFindRec;
  Any: Boolean;
begin
  // Where speech models are kept for all programs that use them (settings.py), if any
  // of this program's kind is there.
  Result := GetEnv('HF_HUB_CACHE');
  if Result = '' then
  begin
    Result := GetEnv('HF_HOME');
    if Result = '' then
      Result := ExpandConstant('{%USERPROFILE}\.cache\huggingface');
    Result := Result + '\hub';
  end;
  Any := False;
  if FindFirst(Result + '\models--Systran--faster-whisper-*', Found) then
  begin
    try
      repeat
        if (Found.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
          Any := True;
      until Any or (not FindNext(Found));
    finally
      FindClose(Found);
    end;
  end;
  if not Any then
    Result := '';
end;

function MayOpenNow(): Boolean;
begin
  // The tick box on the last page: not when it was opened again already, and never
  // when nothing was installed.
  Result := (not OpenedAgain) and (ExitCode = 0);
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo, MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
var
  Icons, Existing: String;
begin
  Icons := 'Start menu';
  if WizardIsTaskSelected('desktopicon') then
    Icons := 'Start menu and desktop';
  Existing := '';
  if FileExists(Part('\python\python.exe')) then
    Existing := 'There is already a version here' + NewLine +
      Space + 'It is replaced. Your recordings, transcripts and settings stay.' + NewLine +
      Space + 'If the program is open, Install closes it. You may be asked whether to open it again.' + NewLine +
      Space + 'If it records a call or is at work on one, the update stops and changes nothing.' + NewLine + NewLine;
  Result := Existing +
    'What' + NewLine +
    Space + '{#AppName} {#PlainVersion}' + NewLine +
    Space + 'It brings what it needs (its own Python {#PythonVersion}) and changes no other program.' + NewLine + NewLine +
    'Where' + NewLine +
    Space + ExpandConstant('{app}') + NewLine +
    Space + 'About {#Megabytes} MB, only for your user' + NewLine +
    Space + 'Recordings and settings are kept apart from it, in' + NewLine +
    Space + DataFolder() + NewLine + NewLine +
    'Icons' + NewLine +
    Space + Icons + NewLine + NewLine +
    'Starts by itself' + NewLine +
    Space + 'No. It runs while you have it open, and until what you started there is done.' + NewLine + NewLine +
    'Goes online' + NewLine +
    Space + 'Not now. The first time you open it, it asks before it downloads' + NewLine +
    Space + 'what recording and transcripts need: {#PartsMegabytes} MB, a speech model of your choice' + NewLine +
    Space + '({#SmallestModel} MB to {#LargestModel}), and {#GpuMegabytes} MB more for an NVIDIA graphics card.' + NewLine + NewLine +
    'Removing it' + NewLine +
    Space + 'Windows'' settings, Apps, Installed apps' + NewLine +
    Space + 'Your recordings stay. Removing the program never deletes them.';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Why: String;
  Code, Found: Integer;
begin
  // Asked after the person has said yes and right before anything is removed, so that
  // no recording can begin in between.
  if CurUninstallStep = usAppMutexCheck then
  begin
    Why := WhyNotNow('remove it again', False);
    if (Why = '') and (not (Unused(Part(Before), 1) and Unused(Part(Coming), 1) and Unused(Part(Going), 1))) then
    begin
      // Something still runs from a version that a power cut left under another name.
      Why := Told(HeldOpen, 'remove it again');
      OpenAgain();
      LetGo();
    end;
    if (Why = '') and DirExists(Part('')) then
    begin
      // A name of its own, so that a version kept for a repair is not touched before
      // this is certain. From here on nothing of the program runs, and nothing of it
      // can start. Its programs are deleted first (Discard); if one of them began in
      // the last moment, the folder gets its name back and nothing is removed.
      Found := InOrder;
      if not (Discard(Part(Going)) and MoveAside(Going)) then
      begin
        Found := HeldOpen;
        if not DirExists(Part('')) then
          Found := NameGone;
      end
      else if (not Discard(Part(Going))) and (not Unused(Part(Going), 1)) then
      begin
        // One of its programs began in the last moment and is whole again (Discard).
        // If only other files could not be deleted, Windows' own removal goes on and
        // says at the end what is left.
        Found := HeldOpen;
        if not RenameSoon(Part(Going), Part('')) then
          Found := NameGone;
      end;
      Why := Told(Found, 'remove it again');
      if Why <> '' then
      begin
        OpenAgain();
        LetGo();
      end;
    end;
    if Why <> '' then
    begin
      Log('Not removed: ' + Why);
      if not UninstallSilent then
        SuppressibleMsgBox(Why, mbError, MB_OK, IDOK);
      Abort;
    end;
  end;
  if CurUninstallStep = usUninstall then
  begin
    RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'LocalCallAssistant');
    // Only icons that are still ours.
    RemoveOwnIcon('{userprograms}');
    RemoveOwnIcon('{userdesktop}');
  end;
  // Removing never deletes recordings. Say where they are, and what else stays.
  if CurUninstallStep = usDone then
  begin
    LetGo();
    if not UninstallSilent then
    begin
      Why := '';
      if DirExists(DataFolder()) then
        Why := DataFolder() + Gap + 'Keep the folder if you want to install {#AppName} again. Otherwise delete it yourself.';
      if DirExists(ExpandConstant('{app}')) then
      begin
        if Why <> '' then
          Why := Why + Gap;
        Why := Why + '{#AppName} is removed, but some of its files could not be deleted. Delete this folder yourself after a restart:' + Gap + ExpandConstant('{app}');
      end;
      if ModelsFolder() <> '' then
      begin
        if Why <> '' then
          Why := Why + Gap;
        Why := Why + 'Speech models stay, because other programs can use them. If you want the space back, delete the folders that begin with models--Systran--faster-whisper here:' + Gap + ModelsFolder();
      end;
      if DirExists(DataFolder()) then
      begin
        // The buttons say what they do.
        if TaskDialogMsgBox('Your recordings, transcripts and settings are still here', Why, mbInformation, MB_YESNO, ['Open the folder', 'Leave it there'], 0) = IDYES then
          ShellExec('open', DataFolder(), '', '', SW_SHOW, ewNoWait, Code);
      end
      else if Why <> '' then
        MsgBox(Why, mbInformation, MB_OK);
    end;
  end;
end;
