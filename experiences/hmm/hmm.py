"""Modèle de Markov caché (HMM) à observations discrètes, en Python pur.

L'état (lecture fluide, difficulté…) est caché ; on n'observe que des indices du regard. À chaque fenêtre
de lecture, le modèle répond à : « vu ce que j'ai observé JUSQU'ICI, quelle est la probabilité de chaque état ? »

    start[i]        probabilité de commencer dans l'état i
    trans[i][j]     probabilité de passer de i à j d'une fenêtre à la suivante (la « mémoire » du modèle)
    emit[i][c][v]   dans l'état i, probabilité de voir la valeur v sur l'indice c

Une observation est un tuple (une valeur entière par indice). Les indices sont supposés indépendants quand
l'état est connu : on multiplie leurs probabilités.
"""
import math
from dataclasses import dataclass

SMOOTH = 0.5       # une valeur jamais vue garde une petite probabilité


def _normal(row):
    total = sum(row)
    return [x / total for x in row]


@dataclass
class HMM:
    start: list
    trans: list
    emit: list

    def _likelihoods(self, seqs) -> dict:
        """P(observation | état), calculée une fois par observation différente."""
        return {o: [math.prod(channel[v] for channel, v in zip(e, o)) for e in self.emit]
                for o in {o for s in seqs for o in s}}

    def _forward(self, seq, table):
        """Passe avant normalisée : (P(état | passé) à chaque pas, facteurs de normalisation)."""
        states = range(len(self.start))
        alphas, scales, before = [], [], None
        for o in seq:
            b = table[o]
            prior = self.start if before is None else \
                [sum(before[i] * self.trans[i][j] for i in states) for j in states]       # prédire…
            a = [prior[j] * b[j] for j in states]                                          # …puis corriger
            c = sum(a)
            before = [x / c for x in a]
            alphas.append(before)
            scales.append(c)
        return alphas, scales

    def filter(self, seq) -> list[list[float]]:
        """P(état | observations jusqu'ici) : utilisable en direct pendant la lecture."""
        return self._forward(seq, self._likelihoods([seq]))[0] if seq else []

    def loglik(self, seqs) -> float:
        table = self._likelihoods(seqs)
        return sum(math.log(c) for s in seqs for c in self._forward(s, table)[1])

    def viterbi(self, seq) -> list[int]:
        """Suite d'états la plus probable (avec toute la séquence : après coup seulement)."""
        table, states = self._likelihoods([seq]), range(len(self.start))
        score = [math.log(self.start[i] * table[seq[0]][i]) for i in states]
        back = []
        for o in seq[1:]:
            best = [max(states, key=lambda i: score[i] + math.log(self.trans[i][j])) for j in states]
            score = [score[best[j]] + math.log(self.trans[best[j]][j] * table[o][j]) for j in states]
            back.append(best)
        path = [max(states, key=lambda i: score[i])]
        for best in reversed(back):
            path.append(best[path[-1]])
        return path[::-1]

    def step(self, seqs) -> "HMM":
        """Une itération de Baum-Welch (EM) : on devine les états, puis on recompte. Sans étiquettes."""
        k = len(self.start)
        states = range(k)
        table = self._likelihoods(seqs)
        start = [SMOOTH] * k
        trans = [[SMOOTH] * k for _ in states]
        seen = [dict.fromkeys(table, 0.0) for _ in states]
        for seq in seqs:
            if not seq:
                continue
            alphas, scales = self._forward(seq, table)
            beta = [1.0] * k
            for t in range(len(seq) - 1, -1, -1):
                gamma = [alphas[t][i] * beta[i] for i in states]
                for i in states:
                    seen[i][seq[t]] += gamma[i]
                if t == 0:
                    for i in states:
                        start[i] += gamma[i]
                    break
                w = [table[seq[t]][j] * beta[j] / scales[t] for j in states]
                for i in states:
                    for j in states:
                        trans[i][j] += alphas[t - 1][i] * self.trans[i][j] * w[j]
                beta = [sum(self.trans[i][j] * w[j] for j in states) for i in states]
        emit = []
        for i in states:
            channels = [[SMOOTH] * len(c) for c in self.emit[i]]
            for o, n in seen[i].items():
                for c, v in enumerate(o):
                    channels[c][v] += n
            emit.append([_normal(c) for c in channels])
        return HMM(_normal(start), [_normal(r) for r in trans], emit)

    def fit(self, seqs, steps: int = 25) -> "HMM":
        model = self
        for _ in range(steps):
            model = model.step(seqs)
        return model
