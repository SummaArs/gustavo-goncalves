#!/usr/bin/env python3
"""Prova da versao nuvem: isolamento entre empresas, nada em disco, expiracao, teto.

Oraculo: para cada cliente HTTP, uma Sessao local recebe as MESMAS operacoes; o
estado que o servidor devolve tem de ser identico ao do oraculo. Se uma sessao
vazar para outra (cookie errado, livro compartilhado), os estados divergem.

    python3 prova_nuvem.py [semente] [rodadas]
    python3 prova_nuvem.py --mutantes        planta 5 bugs; cada um tem de ser pego
"""
from __future__ import annotations

import json
import os
import random
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

DADOS = tempfile.mkdtemp(prefix="concil_nuvem_")
os.environ["CONCILIADOR_DADOS"] = DADOS            # antes de importar o nucleo
sys.path.insert(0, str(Path(__file__).resolve().parent))

import nuvem as N  # noqa: E402
import servidor as S  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402

CAB_OBRIGATORIOS = ["X-Content-Type-Options", "X-Frame-Options", "Content-Security-Policy"]


class Falha(Exception):
    pass


def checa(cond, msg):
    if not cond:
        raise Falha(msg)


class Cliente:
    def __init__(self, base):
        self.base, self.sid = base, None

    def pede(self, rota, corpo=None, sem_cookie=False, cookie=None):
        dados = json.dumps(corpo).encode() if corpo is not None else None
        r = urllib.request.Request(self.base + rota, data=dados, method="POST" if dados else "GET")
        if dados:
            r.add_header("Content-Type", "application/json")
        c = cookie or (None if sem_cookie else self.sid)
        if c:
            r.add_header("Cookie", f"sid={c}")
        try:
            with urllib.request.urlopen(r, timeout=60) as resp:
                cod, cab, b = resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as e:
            cod, cab, b = e.code, e.headers, e.read()
        for k in CAB_OBRIGATORIOS:
            checa(cab.get(k), f"{rota}: cabecalho {k} ausente")
        novo = cab.get("Set-Cookie")
        if novo and not sem_cookie and not cookie:
            sid = novo.split("sid=", 1)[1].split(";", 1)[0]
            checa(self.sid is None, f"{rota}: cookie trocado no meio da sessao")
            self.sid = sid
        return cod, cab, b


def normal(est: dict) -> str:
    est = {k: v for k, v in est.items() if k != "ok"}
    return json.dumps(est, sort_keys=True, ensure_ascii=False, default=str)


def subir():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), N.AlcaNuvem)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def rodada(rng: random.Random, base: str, n_clientes: int, passos: int):
    clientes = [(Cliente(base), S.Sessao(livro=N.LivroMemoria)) for _ in range(n_clientes)]
    for i, (c, o) in enumerate(clientes):
        sem, n = rng.randrange(10_000), rng.randint(8, 30)
        cod, _, b = c.pede("/api/exemplo", {"semente": sem, "n": n})
        checa(cod == 200, f"exemplo {cod} {b[:120]}")
        checa(normal(json.loads(b)) == normal(o.exemplo(sem, n)), "exemplo diverge do oraculo")

    def um_passo(c, o, rng=rng):
        est = o.instantaneo()
        ops = ["estado", "exportar"]
        if est["certos"] or est["fila"]:
            ops += ["decidir"] * 4 + ["tudo"]
        if est["aprovados"]:
            ops += ["desfazer"] * 2
        op = rng.choice(ops)
        if op == "estado":
            cod, _, b = c.pede("/api/estado")
            esperado = o.instantaneo()
        elif op == "exportar":
            tipo = rng.choice(["conciliado", "pendencias"])
            cod, _, b = c.pede(f"/api/exportar/{tipo}.csv")
            checa(cod == 200, f"exportar {cod}")
            checa(b.decode("utf-8-sig") == S.exportar(tipo, o)[1], "csv diverge do oraculo")
            return
        elif op == "decidir":
            v = rng.choice(est["certos"] + est["fila"])["id"]
            acao = rng.choice(["aprovar", "recusar"])
            cod, _, b = c.pede("/api/decidir", {"vinculo": v, "acao": acao})
            esperado = o.decidir(v, acao)
        elif op == "tudo":
            cod, _, b = c.pede("/api/aprovar-tudo", {})
            esperado = o.aprovar_tudo()
        else:
            v = rng.choice(est["aprovados"])["id"]
            cod, _, b = c.pede("/api/desfazer", {"vinculo": v})
            esperado = o.desfazer(v)
        checa(cod == 200, f"{op} {cod} {b[:120]}")
        checa(normal(json.loads(b)) == normal(esperado), f"{op}: servidor diverge do oraculo")

    # intercalado: o pedido de um cliente cai entre os de outro
    for _ in range(passos):
        um_passo(*rng.choice(clientes))

    # concorrente: todos ao mesmo tempo (cada um em sua thread, ordem propria)
    erros = []

    def corre(c, o, r):
        try:
            for _ in range(passos // n_clientes + 1):
                um_passo(c, o, r)
        except Exception as e:  # noqa: BLE001
            erros.append(e)
    ths = [threading.Thread(target=corre, args=(c, o, random.Random(rng.random())))
           for c, o in clientes]
    [t.start() for t in ths]
    [t.join() for t in ths]
    checa(not erros, f"concorrente: {erros[:1]}")
    return clientes


def provas_fixas(base: str):
    c = Cliente(base)
    cod, cab, b = c.pede("/")
    checa(cod == 200 and b"Conciliador" in b and c.sid is None, "site nao serve ou abre sessao a toa")
    cod, _, b = c.pede("/saude")
    checa(cod == 200 and b == b"ok" and c.sid is None, "saude")
    cod, _, b = c.pede("/app")
    checa(cod == 200 and c.sid, "app sem sessao")
    checa(b"~/.conciliador" not in b and b"nada sai do seu computador" not in b,
          "interface promete disco/local na nuvem")
    # cookie forjado / sem cookie -> sessao nova e vazia, nunca a de outro
    c.pede("/api/exemplo", {"semente": 1, "n": 10})
    for forjado in ["x", c.sid[:-1] + ("A" if c.sid[-1] != "A" else "B"), "", "../../etc"]:
        cod, cab, b = c.pede("/api/estado", cookie=forjado or None, sem_cookie=not forjado)
        checa(cod == 200 and json.loads(b).get("vazio") is True, f"cookie forjado {forjado!r} viu dados")
    cod, _, _ = c.pede("/nada")
    checa(cod == 404, "rota inexistente")
    cod, _, _ = c.pede("/nada", {"x": 1})
    checa(cod == 404, "POST fora da api")


def prova_cofre():
    agora = [0.0]
    cf = N.Cofre(ttl=100, teto=3, relogio=lambda: agora[0])
    a, sa, nova = cf.obter(None)
    checa(nova, "primeira sessao")
    agora[0] = 99
    checa(cf.obter(a)[1] is sa, "sessao viva sumiu")
    agora[0] = 199.5          # 100.5 s desde o ultimo uso
    b, sb, nova = cf.obter(a)
    checa(nova and b != a and sb is not sa, "sessao expirada voltou")
    cf.obter(None)
    cf.obter(None)
    try:
        cf.obter(None)
        raise Falha("teto: 4a sessao aceita (devia ser 503)")
    except N.Lotado:
        pass
    checa(len(cf.d) == 3, "teto")


def prova_lotado(base: str):
    velho = N.COFRE
    N.COFRE = N.Cofre(teto=1)
    try:
        Cliente(base).pede("/app")
        cod, _, b = Cliente(base).pede("/app")
        checa(cod == 503, f"lotado devolveu {cod}")
    finally:
        N.COFRE = velho


def tudo(semente: int, rodadas: int) -> dict:
    srv, base = subir()
    try:
        rng = random.Random(semente)
        provas_fixas(base)
        prova_cofre()
        prova_lotado(base)
        passos = 0
        for _ in range(rodadas):
            nc, p = rng.randint(2, 5), rng.randint(10, 30)
            rodada(rng, base, nc, p)
            N.COFRE.d.clear()       # rodada = um lote de empresas; o teto tem prova propria
            passos += p + nc * (p // nc + 1) + nc
        checa(not any(Path(DADOS).iterdir()), f"algo foi escrito em disco: {list(Path(DADOS).iterdir())}")
        return {"rodadas": rodadas, "operacoes": passos}
    finally:
        srv.shutdown()


# ---------------------------------------------------------------- mutantes

def mutantes():
    ok = 0
    orig_obter, orig_init, orig_cab = N.Cofre.obter, N.LivroMemoria.__init__, dict(N.SEGURANCA)
    orig_ev = N.LivroMemoria.eventos

    def m1(self, sid):                       # todos dividem a primeira sessao
        sid2, s, nova = orig_obter(self, sid)
        if not hasattr(self, "_um"):
            self._um = (sid2, s)
        return self._um[0], self._um[1], nova

    compartilhada = []

    def m2(self, caixa="padrao"):            # lista de eventos compartilhada
        orig_init(self, caixa)
        self._ev = compartilhada

    def m3(self, sid):                       # ignora o TTL
        self.ttl = 10 ** 12
        return orig_obter(self, sid)

    def m4(self, sid):                       # lotou -> derruba a mais antiga em vez de 503
        if len(self.d) >= self.teto and not (sid and sid in self.d):
            del self.d[next(iter(self.d))]
        return orig_obter(self, sid)

    def m5():
        N.SEGURANCA.pop("X-Frame-Options")

    def m6(self):                            # livro em disco de novo
        with open(Path(DADOS) / "vazou.jsonl", "a") as f:
            f.write("x\n")
        return orig_ev(self)

    planos = [("sessao unica", lambda: setattr(N.Cofre, "obter", m1)),
              ("livro compartilhado", lambda: setattr(N.LivroMemoria, "__init__", m2)),
              ("sem expiracao", lambda: setattr(N.Cofre, "obter", m3)),
              ("lotado derruba", lambda: setattr(N.Cofre, "obter", m4)),
              ("sem X-Frame-Options", m5),
              ("grava em disco", lambda: setattr(N.LivroMemoria, "eventos", m6))]
    for nome, planta in planos:
        planta()
        N.COFRE = N.Cofre()
        try:
            tudo(11, 3)
            print(f"  mutante {nome:22} SOBREVIVEU  <- a prova e cega aqui")
        except (Falha, AssertionError, KeyError, ValueError, TypeError) as e:
            ok += 1
            print(f"  mutante {nome:22} pego: {str(e)[:70]}")
        finally:
            N.Cofre.obter, N.LivroMemoria.__init__ = orig_obter, orig_init
            N.LivroMemoria.eventos = orig_ev
            N.SEGURANCA.clear()
            N.SEGURANCA.update(orig_cab)
            for p in Path(DADOS).iterdir():
                p.unlink()
    print(f"\n  mutantes pegos: {ok}/{len(planos)}")
    return ok == len(planos)


if __name__ == "__main__":
    if "--mutantes" in sys.argv:
        sys.exit(0 if mutantes() else 1)
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    semente = int(args[0]) if args else 2026
    rodadas = int(args[1]) if len(args) > 1 else 25
    try:
        r = tudo(semente, rodadas)
    except Falha as e:
        print(f"REPROVADO (semente {semente}): {e}")
        sys.exit(1)
    print(f"APROVADO  semente {semente}: {r['rodadas']} rodadas, ~{r['operacoes']} operacoes "
          f"HTTP comparadas ao oraculo, 0 violacoes; nada em disco")
