#!/usr/bin/env python3
"""Conciliador na nuvem (Fly.io) — o mesmo nucleo, varias empresas ao mesmo tempo.

Diferenca para o servidor local (servidor.py), e so ela:
  - cada navegador ganha uma sessao propria (cookie aleatorio); uma nunca ve a outra;
  - NADA vai para disco: arquivos e decisoes vivem so na memoria da sessao,
    que some depois de TTL segundos sem uso (argumento de venda e de LGPD);
  - teto de sessoes: lotou -> 503 "tente em instantes" (falha fechada; nunca
    derruba o trabalho de quem ja esta usando para abrir vaga a outro);
  - "/" e a pagina de apresentacao; o sistema fica em "/app".

    python3 nuvem.py              sobe em 0.0.0.0:8080 (PORTA muda)
"""
from __future__ import annotations

import os
import secrets
import threading
import time
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path

import servidor as S
from nucleo.livro import Livro

AQUI = Path(__file__).resolve().parent
TTL = int(os.environ.get("CONCILIADOR_TTL", "3600"))
MAX_SESSOES = int(os.environ.get("CONCILIADOR_MAX", "150"))
S.TETO_UPLOAD = 12 * 1024 * 1024        # por arquivo; a maquina tem 512 MB
S.caixas = lambda: []                   # a lista de caixas e do disco local: na nuvem, nenhuma

SEGURANCA = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": ("default-src 'self'; script-src 'self' 'unsafe-inline'; "
                                "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                                "frame-ancestors 'none'; form-action 'self'; base-uri 'none'"),
}


class LivroMemoria(Livro):
    """O mesmo livro de eventos, mas a lista mora na sessao, nunca em arquivo."""

    def __init__(self, caixa: str = "padrao"):
        self.caixa = caixa
        self._cache = None
        self._ev: list[dict] = []           # por instancia: nunca atributo de classe

    def registrar(self, acao: str, **dados) -> dict:
        ev = {"ts": round(time.time(), 3), "acao": acao, **dados}
        chave = ev.get("vinculo") or ev.get("chave")
        if chave and acao in ("aprovado", "rejeitado"):
            atual = self.estado()
            if chave in (atual["aprovados"] if acao == "aprovado" else atual["rejeitados"]):
                return {"ok": True, "repetido": True}
        self._ev.append(ev)
        self._cache = None
        return {"ok": True}

    def eventos(self):
        return list(self._ev)


class Lotado(Exception):
    pass


class Cofre:
    """sid -> [Sessao, ultimo_uso]. Relogio injetavel para a prova de expiracao."""

    def __init__(self, ttl=TTL, teto=MAX_SESSOES, relogio=time.monotonic):
        self.ttl, self.teto, self.relogio = ttl, teto, relogio
        self.d: dict[str, list] = {}
        self.trava = threading.Lock()

    def obter(self, sid: str | None):
        with self.trava:
            agora = self.relogio()
            for k in [k for k, (_, t) in self.d.items() if agora - t > self.ttl]:
                del self.d[k]
            if sid and sid in self.d:
                self.d[sid][1] = agora
                return sid, self.d[sid][0], False
            if len(self.d) >= self.teto:
                raise Lotado()
            novo = secrets.token_urlsafe(24)
            self.d[novo] = [S.Sessao(livro=LivroMemoria), agora]
            return novo, self.d[novo][0], True


COFRE = Cofre()

# a interface local promete "nada sai do seu computador" e "fica gravado"; na nuvem
# isso seria mentira, entao a frase muda aqui (e so aqui) — cada troca tem de existir 1x
_TROCAS = [
    ("nada sai do seu computador", "processado em memória, nada fica guardado"),
    ("Cada confirmação e cada recusa ficam gravadas e melhoram o mês seguinte.",
     "Cada confirmação ou recusa refaz a conciliação na hora — e pode promover outra sugestão a certeza."),
    ("Suas decisões ficam em <code>~/.conciliador/${esc(e.caixa)}.jsonl</code> — arquivo de eventos, nada é sobrescrito.",
     "Nada fica guardado no servidor: arquivos e decisões vivem só nesta sessão e somem após 1 hora sem uso. Exporte os CSVs antes de sair."),
    ("<title>Conciliador</title>", "<title>Conciliador · Imcorptec</title>"),
]


def _interface() -> bytes:
    html = (AQUI / "web" / "interface.html").read_text(encoding="utf-8")
    for a, b in _TROCAS:
        assert html.count(a) == 1, f"interface mudou, troca perdida: {a[:40]}"
        html = html.replace(a, b)
    return html.encode()


INTERFACE = _interface()
SITE = (AQUI / "web" / "site.html").read_bytes()


class AlcaNuvem(S.Alca):
    server_version = "Conciliador"
    sys_version = ""

    def sessao(self):
        return self._sessao

    def end_headers(self):
        for k, v in SEGURANCA.items():
            self.send_header(k, v)
        if getattr(self, "_cookie", None):
            seguro = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
            self.send_header("Set-Cookie", f"sid={self._cookie}; Path=/; HttpOnly; "
                                           f"SameSite=Strict; Max-Age={TTL}{seguro}")
            self._cookie = None
        super().end_headers()

    def _abrir_sessao(self) -> bool:
        c = SimpleCookie()
        try:
            c.load(self.headers.get("Cookie", ""))
        except Exception:
            pass
        sid = c["sid"].value if "sid" in c else None
        try:
            sid, self._sessao, nova = COFRE.obter(sid)
        except Lotado:
            self._json({"erro": "muitos usuários agora — tente em instantes"}, 503)
            return False
        self._cookie = sid if nova else None
        return True

    def do_GET(self):
        p = self.path.split("?", 1)[0]
        if p in ("/", "/index.html"):
            return self._envia(SITE, "text/html; charset=utf-8")
        if p == "/saude":
            return self._envia(b"ok", "text/plain; charset=utf-8")
        if p == "/app":
            if self._abrir_sessao():
                self._envia(INTERFACE, "text/html; charset=utf-8")
            return
        if p.startswith("/api/"):
            if self._abrir_sessao():
                super().do_GET()
            return
        return self._json({"erro": "rota inexistente"}, 404)

    def do_POST(self):
        if not self.path.split("?", 1)[0].startswith("/api/"):
            return self._json({"erro": "rota inexistente"}, 404)
        if self._abrir_sessao():
            super().do_POST()


def servir(porta: int, host: str = "0.0.0.0"):
    srv = ThreadingHTTPServer((host, porta), AlcaNuvem)
    srv.daemon_threads = True
    print(f"Conciliador (nuvem) em http://{host}:{porta}  ttl={TTL}s teto={MAX_SESSOES}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    servir(int(os.environ.get("PORTA", "8080")), os.environ.get("HOST", "0.0.0.0"))
