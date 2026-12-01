"""Warm, screen-sized companion face, drawn locally with simple shapes."""
import math
import pygame
from pygame import gfxdraw


class Face:
    INK = '#BE9D68'
    HIGHLIGHT = '#DDC797'
    MOUTH_WIDTH = 120

    def __init__(self):
        self.blush = pygame.Surface((640, 480), pygame.SRCALPHA)
        # Cache soft blush. No head, outline, nose, ears, eyebrows or shadow.
        for x in (158, 482):
            for inset in range(28):
                alpha = 3 + inset*3
                pygame.draw.ellipse(self.blush, (199, 122, 104, alpha),
                                    (x-48+inset, 264+inset*.4,
                                     96-inset*2, 38-inset*.8))

    @staticmethod
    def ellipse(target, tint, x, y, rx, ry):
        args = (target, round(x), round(y), max(1, round(rx)), max(1, round(ry)), pygame.Color(tint))
        gfxdraw.filled_ellipse(*args)
        gfxdraw.aaellipse(*args)

    @staticmethod
    def smile(target, tint, offset=0):
        center_x = 320
        # Grow equally on both sides so resizing keeps the smile centered.
        points = [(round(center_x+Face.MOUTH_WIDTH*(t/24-.5)),
                   round(350+offset+15*math.sin(math.pi*t/24)))
                  for t in range(25)]
        pygame.draw.lines(target, tint, False, points, 17)
        pygame.draw.aalines(target, tint, False, points)
        for x, y in (points[0], points[-1]):
            Face.ellipse(target, tint, x, y, 3, 3)

    def draw(self, target, seconds, state='ready', level=0):
        # A very small, slow breath keeps standby alive without distracting motion.
        bob = round(2*math.sin(seconds*math.tau/4.8))
        target.blit(self.blush, (0, bob))
        phase = seconds % 7.3
        blink = max(0, 1-abs(phase-6.8)/.13)
        openness = max(.065, 1-blink)
        thinking = state in ('thinking', 'connecting')
        dx, dy = (-7, -9) if thinking else (0, 0)
        dy += bob
        height = 60 if state == 'listening' else 53
        for x in (211, 429):
            self.ellipse(target, self.INK, x+dx, 206+dy, 47, height*openness)
            if openness > .65:
                self.ellipse(target, self.HIGHLIGHT, x+dx-14, 187+dy, 12, 15)
                self.ellipse(target, self.HIGHLIGHT, x+dx+15, 225+dy, 5, 6)
        # Only actual audio volume animates the mouth; silence restores the smile.
        amount = min(1., max(0., level)) if state == 'speaking' else 0
        if amount > .015:
            height = 8+22*math.sqrt(amount)
            self.ellipse(target, self.INK, 320, 316+bob, self.MOUTH_WIDTH/2, height)
            if amount > .12:
                self.ellipse(target, '#D2977B', 320, 316+bob+height*.48,
                             13, height*.28)
        else:
            self.smile(target, self.INK, bob)
