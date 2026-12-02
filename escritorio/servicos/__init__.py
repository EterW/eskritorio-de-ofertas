"""Camada de serviços: o que a interface usa para falar com o domínio.

A UI nunca chama rede ou LLM direto; ela chama estes serviços, que rodam o
trabalho longo no ``Executor`` e devolvem estado pronto para desenhar.
"""
