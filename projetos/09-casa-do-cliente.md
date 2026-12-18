# A casa do cliente

Um conceito que nasceu dentro das implantações e que eu levei até funcionar de verdade.

## O problema

Os sistemas que a gente construía pros clientes moravam numa plataforma que nem o cliente nem a gente controlava. Ficava pronto rápido. Mas se a plataforma mudasse o preço, caísse ou fechasse, o cliente não tinha pra onde ir com o próprio sistema.

## A ideia

A casa é do cliente. A gente só administra e cuida.

Cada empresa tem o sistema rodando numa conta de nuvem dela, com os dados dela, num banco Postgres comum que pode ser levado pra qualquer lugar. A gente entra como administradora de condomínio: cuida da portaria, da manutenção e das contas. Se um dia o cliente trocar de administradora, o prédio continua dele.

## Como cheguei lá

- Antes de escolher onde morar, montei um campo de provas: destruí e restaurei um Postgres, ataquei o meu próprio banco 300 vezes (0 violações, 3 de 3 bugs plantados acusados) e fiz a prova de saída, levando um cliente de um fornecedor de banco pra outro e de volta, idêntico, com login funcionando.
- Um instalador monta a casa inteira na conta do cliente. Um médico automático passa em cada casa de poucos em poucos minutos, conserta sozinho o que tem conserto conhecido e só chama gente quando precisa.
- O cuidado não cresce junto com o número de casas: o mesmo vigia que olha uma olha cem. Isso é o que deixa fazer em escala.
- Custo medido, não estimado: com o sistema ligado o tempo todo, o ambiente de 10 usuários dava R$ 461 por mês. Troquei o relógio interno por um pulso que acorda o sistema só quando tem trabalho, e caiu pra R$ 75.
- Fechei as lacunas pensando em auditoria: cópia de segurança com ensaio de restauração todo mês, inventário de dependências com checagem de vulnerabilidade em cada entrega (achou e corrigiu duas) e controles mapeados pra ISO 27001 e SOC 2.
- O assistente de IA roda no Google do próprio cliente, sem chave guardada em lugar nenhum.

## O que quebrou

Com o tempo, a ronda do vigia ficou mais lenta que o intervalo entre rondas e uma começou a atropelar a outra. Nenhum desenho no papel mostrava isso. Só apareceu com casas de verdade rodando.

## O que eu levo disso

Melhorar não é atualizar pra sempre. A meta é terminar e congelar, como um relógio suíço, e mexer depois só por defeito provado ou lei nova. E o cerne é o software do cliente: painel, alarme e cuidado são o entorno. Se o software for ruim, nada em volta salva.
