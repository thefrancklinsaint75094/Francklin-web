-- /ravi jeudi : un rechargement saisi en retard va dans l'onglet de la nuit choisie (comme /ventes jeudi).
alter table restocks add column if not exists night date;   -- vide : la nuit de created_at
