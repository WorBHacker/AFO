-- (82.2) The chat's choice of model: «auto» - «Авто» picks for each message; NULL - the model of its last answer.
ALTER TABLE conversations ADD COLUMN model_choice TEXT;
