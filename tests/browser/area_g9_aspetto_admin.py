"""Pannello Shield acceso solo qui, con chiavi e secondo fattore inventati; in piu' il registro dei sistemi AI."""
import area_admin_shield
import area_amministrazione

MIGRAZIONI = (*area_admin_shield.MIGRAZIONI, *area_amministrazione.MIGRAZIONI)
VARIABILI = area_admin_shield.VARIABILI
