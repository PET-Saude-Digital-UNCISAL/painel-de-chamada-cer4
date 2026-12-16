"""Limite de tentativas de login (protecao contra forca bruta).

Usa o cache do Django: cada falha incrementa um contador por CPF e outro por
IP, que expira sozinho ao fim da janela. Passou do maximo, novas tentativas
sao recusadas ate o contador expirar -- mesmo que a senha esteja certa, para
nao dar a um atacante uma forma de confirmar o acerto durante o bloqueio.

O cache padrao (LocMemCache) e por processo: com varios workers cada um conta
separado. Em producao com mais de um processo, configure CACHES com um backend
compartilhado (Redis, Memcached ou cache em banco).
"""
from django.conf import settings
from django.core.cache import cache

MENSAGEM_BLOQUEIO = "Muitas tentativas de acesso. Aguarde alguns minutos e tente novamente."


class LoginBloqueado(Exception):
    """Levantada quando o CPF ou o IP excedeu o limite de falhas."""


def ip_do_cliente(request) -> str:
    """IP de quem fez a requisicao. Atras de proxy (Render), o REMOTE_ADDR e
    o do proxy; por isso le o X-Forwarded-For contando de tras para frente
    `NUM_PROXIES_CONFIAVEIS` entradas -- valores a esquerda sao enviados pelo
    cliente e podem ser forjados."""
    proxies = settings.NUM_PROXIES_CONFIAVEIS
    encaminhados = [p.strip() for p in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if p.strip()]
    if proxies and len(encaminhados) >= proxies:
        return encaminhados[-proxies]
    return request.META.get("REMOTE_ADDR", "")


def _chave(tipo: str, valor: str) -> str:
    return f"login-falhas:{tipo}:{valor}"


def _limites(cpf: str, ip: str):
    yield _chave("cpf", cpf), settings.LOGIN_MAX_FALHAS_POR_CPF
    if ip:
        yield _chave("ip", ip), settings.LOGIN_MAX_FALHAS_POR_IP


def exigir_livre(cpf: str, ip: str = "") -> None:
    """Levanta LoginBloqueado se o CPF ou o IP ja estourou o limite."""
    for chave, maximo in _limites(cpf, ip):
        if cache.get(chave, 0) >= maximo:
            raise LoginBloqueado(MENSAGEM_BLOQUEIO)


def registrar_falha(cpf: str, ip: str = "") -> None:
    for chave, _ in _limites(cpf, ip):
        cache.add(chave, 0, timeout=settings.LOGIN_JANELA_SEGUNDOS)  # cria so se nao existir
        try:
            cache.incr(chave)
        except ValueError:  # expirou entre o add e o incr
            cache.set(chave, 1, timeout=settings.LOGIN_JANELA_SEGUNDOS)


def limpar(cpf: str) -> None:
    """Login bem-sucedido zera o contador do CPF (o do IP segue valendo)."""
    cache.delete(_chave("cpf", cpf))
