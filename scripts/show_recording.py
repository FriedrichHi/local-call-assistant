"""Open the real recording page with invented data and no server, microphone or network.

    python scripts/show_recording.py long
    python scripts/show_recording.py --no-browser lost

Use only invented questions. Reload to reset the scene. Ctrl+C removes the temporary page.
The same script works with the earlier page for comparison.
"""

from __future__ import annotations

import argparse
import shutil
import tempfile
import threading
import sys
import webbrowser
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "src/local_call_assistant/web/static"
STATES = ("starting", "recording", "paused", "silent", "lost", "both-lost", "offline",
          "saving", "unanswered", "on", "off", "writing", "short", "long", "error",
          "no-model", "no-claude", "live-off", "disk")

# Stand in at the page's HTTP boundary, including the recorder's stream of status lines.
SCRIPT = r"""
(() => {
  const scene = "SCENE";
  const sides = ["microphone", "computer"];
  const devices = {microphone: {name:"Studio USB", id:"mic"}, computer:{name:"Cloud headphones", id:"out"}};
  const source = {source:"Notebook", title:"Inselreise", where:"reise.md", passage:1, changed:"2026-12-12"};
  const text = "Die Fotos kommen bis Freitag.";
  const review = {client:"mine", problems:[], limit:"", held_whole:0, held_passages:0,
    held_reasons:{}, passage_reasons:{}};
  const page = {id:"d1", ticket:false, chosen:true, passages:1, held_passages:0, size:text.length,
    title:source.title, source:source.source, where:source.where, changed:source.changed};
  let pack = {...review, generation:1, stage:"searching", manual:{}, addition:null, picker:true,
    send:true, everything:null, documents:[page]};
  const extra = {...page, source:"source-1", title:"Agenda", where:"agenda.md"};
  const status = {
    job_id:"invented", state:["paused","saving","starting"].includes(scene) ? scene : "recording",
    seconds:732, devices, level:{microphone:.04, computer:.12},
    lost:scene==="both-lost" ? sides : scene==="lost" ? ["computer"] : [],
    silent:scene==="silent" ? ["microphone"] : [], waiting_seconds:scene==="both-lost" ? 43 : null,
    low_space:scene==="disk",
    live:scene==="live-off" ? null : {lines:[{side:"computer", text:"Wann kommen die Fotos?"},
      {side:"microphone", text}], behind:2, pass_seconds:1},
    live_help:{choice:["unanswered","off"].includes(scene) ? "off" : "asked", note:""},
    help_revision:scene==="unanswered" ? "" : new Date(Date.now()-480000).toISOString(),
    help_seconds:480, cards:[], card_busy:scene==="writing",
    names_problem:scene==="no-model" ? "The name model is missing. Download it in Settings." : "",
    claude_problem:scene==="no-claude" ? "Install Claude Code and sign in." : ""
  };
  for (const side of [...status.lost, ...status.silent]) status.level[side]=0;
  function card(asked="Wann kommen die Fotos?") {
    const long = [
      text,
      "Die Redaktion wählt aus den Bildern zuerst die Aufnahmen für die Startseite aus. Für die einzelnen Reiseziele brauchen wir zusätzlich je ein Querformat für große Bildschirme und ein Hochformat fürs Telefon.",
      "Vor der Veröffentlichung prüfen wir, für welche Bilder eine schriftliche Erlaubnis vorliegt. Die Liste enthält auch die gewünschte Schreibweise der Bildnachweise und die vereinbarte Nutzungsdauer.",
      "Die neuen Bildbeschreibungen sollen erklären, was für die Reise wichtig ist. Bei der Fähre ist das zum Beispiel der stufenlose Zugang zum unteren Deck. Der Dateiname allein hilft hier nicht weiter.",
      "Am Montag sehen wir uns die Vorschau gemeinsam an. Dann entscheiden wir, welche Motive noch fehlen und ob die Karte zusammen mit den Aufnahmen auf kleinen Bildschirmen gut zu erkennen ist.",
      "Offen ist noch, wer die Freigabe erteilt. Im Gespräch wurde dafür kein Name genannt. Auch in den Notizen steht nur der Liefertermin. Bitte vor der Veröffentlichung ein kurzes Ja der Redaktion einholen."
    ];
    return {kind:"ask", asked, id:String(status.cards.length+1), at:new Date().toISOString(),
      seconds:3, sent:JSON.stringify({question:asked, call:text, passages:source.title}),
      points:Array.from({length:scene==="long"?6:1}, (_,i)=>({
        text:long[i], sources:[source]}))};
  }
  if (["short","long"].includes(scene)) status.cards.push(card());
  const json = (data, code=200) => new Response(JSON.stringify(data), {status:code});
  const error = () => json({error:"Claude did not answer. Check your sign-in and try again."},502);
  let stream, disconnected = false;
  function publish() {
    if (stream) stream.enqueue(new TextEncoder().encode(JSON.stringify(status)+"\n"));
  }
  window.fetch = async (path, options={}) => {
    const body = JSON.parse(options.body || "{}");
    switch (path) {
      case "/api/jobs": return json({jobs:[], damaged:[], audio_destination:"local"});
      case "/api/recorder":
        if (disconnected) throw Error();
        return new Response(new ReadableStream({start(controller) {
          stream=controller;
          publish();
          if (scene==="offline") setTimeout(()=>{
            disconnected=true; stream.error(Error()); stream=null;
          },250);
        }}));
      case "/api/recorder/answer": return json({});
      case "/api/recorder/devices":
        return json(Object.fromEntries(sides.map(side=>[side,[devices[side],{name:"Spare",id:"spare"}]])));
      case "/api/recorder/change":
        devices[body.side]={id:body.device_id,name:"Spare"};
        status.lost=status.lost.filter(side=>side!==body.side);
        status.waiting_seconds=null; status.silent=[]; break;
      case "/api/recorder/pause": status.state="paused"; break;
      case "/api/recorder/resume": status.state="recording"; break;
      case "/api/recorder/stop":
        status.state="saving";
        setTimeout(()=>{status.state="idle"; status.job_id=null; publish();},900); break;
      case "/api/recorder/live-help":
        status.live_help={choice:body.choice,note:body.note};
        status.cards=[]; status.help_revision=new Date().toISOString(); status.help_seconds=0;
        publish(); return json(status.live_help);
      case "/api/live-help": return json(pack);
      case "/api/live-help/context":
        if (body.action==="pick") return json({token:"selection"});
        if (body.action==="read") {
          pack.addition={...review,id:"preview",count:1,keep:false,send:true,documents:[extra]};
          return json(pack);
        }
        if (body.action==="use") {
          pack.documents.push({...extra,id:"a"+pack.generation+"-d1"});
          pack.manual[extra.source]=false;
        } else if (body.action==="remove") {
          pack.documents=pack.documents.filter(d=>d.source!==body.id);
          delete pack.manual[body.id];
          status.cards=[];
        } else if (body.action==="cancel") {
          pack.addition=null;
          return json(pack);
        } else return json({error:"Unknown choice"},400);
        pack.generation++;
        pack.addition=pack.everything=null;
        publish(); return json(pack);
      case "/api/live-help/everything":
        pack.everything={stage:"ready",documents:pack.documents.length,passages:pack.documents.length,
          held_whole:0,held_reasons:{},problems:[],limit:""}; return json(pack);
      case "/api/live-help/search": return json({...body,found:[{...source,document:"d1",text}]});
      case "/api/live-help/end":
        pack={stage:"pick",generation:pack.generation+1,clients:["mine"],ended:"The package was ended."};
        status.cards=[]; publish(); return json(pack);
      case "/api/live-help/web-words": return json({words:"Inselreise"});
      case "/api/live-help/web":
      case "/api/live-help/ask": {
        const revision=status.help_revision;
        await new Promise(resolve=>setTimeout(resolve,900));
        if (revision!==status.help_revision || scene==="error") return error();
        const result=body.words ? {kind:"web",words:body.words,results:[],seconds:1} : card(body.question || undefined);
        status.cards.unshift(result); publish(); return json(result);
      }
      default: return json({},404);
    }
    publish(); return json({});
  };
  setInterval(()=>{if(status.state==="recording") {status.seconds++; status.help_seconds++;} publish();},1000);
  document.addEventListener("DOMContentLoaded",()=>{
    if(scene==="error" || scene==="writing") setTimeout(()=>{
      document.getElementById("cards-message").textContent=scene==="writing" ?
        "Writing the card ..." : "Claude did not answer. Check your sign-in and try again.";
    },300);
  });
})();
"""


def preview(folder: Path, state: str) -> Path:
    if state not in STATES:
        raise ValueError("Unknown scene")
    shutil.copytree(STATIC, folder / "static")
    page = folder / "index.html"
    html = (STATIC / "page.html").read_text(encoding="utf-8").replace('"/static/', '"static/')
    script = SCRIPT.replace("SCENE", state)
    page.write_text(html.replace("</head>", f"<script>{script}</script></head>"),
                    encoding="utf-8")
    return page


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", choices=STATES, nargs="?", default="recording")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="lca-recording-") as folder:
        url = preview(Path(folder), args.state).as_uri()
        print(url, flush=True)
        if not args.no_browser and sys.stdin.isatty() and sys.stdout.isatty():
            if input("Press Enter to open the page in your browser ") == "":
                webbrowser.open(url)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
