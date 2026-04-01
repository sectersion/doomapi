from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, EmailStr
import secrets
from db import *

api = FastAPI()

##REMOVE, TEMPORARY FOR TESTING
init_db()

class RegisterRequest(BaseModel):
    username: str
    email: EmailStr

class NewInstanceRequest(BaseModel):
    token: str

@api.post("/register")
async def register(body: RegisterRequest):
    # generate and return an API key
    key = "doom_" + secrets.token_urlsafe(32)
    add_user(body.email, body.username, key)
    return {"token": key}



@api.post("/v1/get/new_instance")
async def new_instance(body: NewInstanceRequest):
    # spawn a DOOM instance, return its id and endpoint URLs
    if not authenticate_user(body.token):
        raise HTTPException(status_code=401, detail="Invalid token")

    instance_id = "placeholder"
    return {"instance_id": instance_id}


# POST /v1/get/new_instance
# - accepts: api_key, wad (doom1/doom2/freedoom1/freedoom2)
# - spawns a DOOM instance
# - returns instance_id and endpoint URLs

# GET /v1/instances
# - returns all active instances for this API key

# POST /v1/{instance_id}/input
# - accepts: key, action (press/hold/release)
# - sends keypress to the instance

# GET /v1/{instance_id}/screen
# - returns current frame as JPEG

# GET /v1/{instance_id}/audio
# - returns last 30s of audio as OGG

# DELETE /v1/{instance_id}/destroy
# - kills the instance and cleans up